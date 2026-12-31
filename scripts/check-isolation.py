"""Read-only Docker checks. Only report identities, networks, grants and counts."""

import json
import subprocess

PROJECT = "tariff-radar-test"
ROLES = ("web", "collector", "processor", "agent", "db", "browser", "speech")
PREFIX = PROJECT + "-radar-test-"


def docker(*cmd):
    return subprocess.check_output(["docker", *cmd], text=True).strip()


def check():
    entries = {}
    for role in ROLES:
        container = PREFIX + role + "-1"
        fmt = """{"id":"{{.Id}}","started":"{{.State.StartedAt}}","project":"{{index .Config.Labels "com.docker.compose.project"}}","networks":{{json .NetworkSettings.Networks}},"mounts":{{json .Mounts}},"image":"{{.Config.Image}}","health":"{{.State.Health.Status}}","memory":{{.HostConfig.Memory}},"cpu":{{.HostConfig.NanoCpus}},"ports":{{json .NetworkSettings.Ports}}}"""
        v = json.loads(docker("inspect", "--format", fmt, container))
        assert v["project"] == PROJECT
        assert v["health"] == "healthy", (role, v["health"])
        assert v["memory"] and v["cpu"]
        networks = set(v["networks"])
        expected = {PROJECT + "_private"}
        if role == "web":
            expected.add(PROJECT + "_edge")
            expected.add(PROJECT + "_speech")
            assert "api" not in (v["networks"][PROJECT + "_edge"].get("Aliases") or [])
        if role in ("collector", "processor"):
            expected.add(PROJECT + "_outbound")
        if role == "agent":
            expected.add(PROJECT + "_agent-egress")
            expected.add(PROJECT + "_browsing")
        if role in ("browser", "speech"):
            net = "_browsing" if role == "browser" else "_speech"
            expected = {PROJECT + net}
            assert (
                docker(
                    "network",
                    "inspect",
                    "--format",
                    "{{.Internal}}",
                    PROJECT + net,
                )
                == "true"
            )
            assert not v["mounts"] or all(m["Type"] == "tmpfs" for m in v["mounts"])
            docker(
                "exec",
                container,
                "python",
                "-c",
                "import os;assert not any(os.getenv(k) for k in ('DATABASE_URL','RADAR_AGENT_TOKEN','RADAR_VAULT_KEY','RADAR_HASH'))",
            )
        assert networks == expected
        mounts = {m["Name"] for m in v["mounts"] if m["Type"] == "volume"}
        assert not any(m["Type"] == "bind" for m in v["mounts"])
        assert all(m.startswith(PROJECT + "_test-") for m in mounts)
        if role == "agent":
            assert all(not m["RW"] for m in v["mounts"] if m["Type"] == "volume")
        for bindings in v["ports"].values():
            if bindings:
                assert role == "web" and all(
                    b["HostIp"] == "127.0.0.1" for b in bindings
                )
        entries[role] = [v["id"][:12], v["started"], v["image"]]
    grants = docker(
        "exec",
        PREFIX + "db-1",
        "psql",
        "-At",
        "-U",
        "radar_test",
        "-d",
        "radar_test",
        "-c",
        """SELECT has_table_privilege('radar_capture','radar','select'),
         has_table_privilege('radar_capture','capture_results','insert'),
         has_table_privilege('radar_reader','radar','select'),
         has_table_privilege('radar_reader','radar','update'),
         has_table_privilege('radar_reader','capture_blobs','select'),
         has_column_privilege('radar_capture','capture_attempts','progress','update'),
         has_column_privilege('radar_capture','capture_attempts','request_id','update'),
         has_column_privilege('radar_reader','capture_attempts','progress','select')""",
    )
    assert grants == "f|t|t|f|f|t|f|f", grants
    for role in ("collector", "agent", "processor", "web"):
        docker(
            "exec",
            PREFIX + role + "-1",
            "python",
            "-c",
            "import os; assert not (os.getenv('POLZA_API_KEY') or os.getenv('POLZA_AI_API_KEY')); assert os.getenv('RADAR_ENV')=='test'",
        )
    for role in ("agent", "collector", "processor"):
        docker(
            "exec",
            PREFIX + role + "-1",
            "python",
            "-c",
            "import os; assert not os.getenv('RADAR_VAULT_KEY')",
        )
    docker(
        "exec",
        PREFIX + "web-1",
        "python",
        "-c",
        "import os; from cryptography.fernet import Fernet; Fernet(os.environ['RADAR_VAULT_KEY'].encode())",
    )
    print(json.dumps(entries, sort_keys=True))


if __name__ == "__main__":
    check()
