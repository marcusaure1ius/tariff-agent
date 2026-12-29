"""Versioned instructions and memory are verified against saved public editions."""

import json
from hashlib import sha256

import pytest

from app import book_rules as rules
from app import book_skills as skills
from app import identity, identity_db, research, store
from app.research_plan import Request

PHRASE = "Перевод физическим лицам сверх лимита"
TARGET = "сверх лимита 1,9%"
HIT = PHRASE + " 1,9% в Москве для ЮЛ"
A = "https://alfabank.ru/one.pdf"
B = "https://alfabank.ru/two.pdf"


def edition(url, final, *, title="Тарифный сборник", bank="alfa", active=True):
    pages = {"Стр. 1": "Содержание", "Стр. 2": "Архивные условия", "Стр. 3": final}
    digest = sha256(json.dumps(pages).encode()).hexdigest()
    doc = dict(
        id=store.uid(),
        url=url,
        hash=digest,
        bank=bank,
        title=title,
        date=store.now(),
        active=active,
        kind="pdf",
        rows=[],
    )
    with store.LOCK:
        state = store.load()
        (store.ROOT / "files").mkdir(exist_ok=True, parents=True)
        store.save_text(digest, pages)
        state["docs"].append(doc)
        store.commit(state)
    return doc


@pytest.fixture
def team(monkeypatch):
    monkeypatch.setenv("RADAR_ACCESS", "personal")
    identity_db.initialize()
    with identity_db.connect(write=True) as c:
        users = {}
        for role in ("editor", "lead", "observer", "external"):
            uid = identity.account(c, role, role, "unused")
            if role != "external":
                c.run(
                    "INSERT INTO membership(team,account,role) VALUES('rko',?,?)",
                    (uid, role),
                )
            users[role] = identity.lookup(c, uid)
    ctx = identity.current.set(users["lead"])
    edition(A, HIT)
    edition(B, PHRASE + " 0% для ИП")
    edition("", HIT)
    edition("https://alfabank.ru/old.pdf", HIT, active=False)
    edition("https://sberbank.ru/old.pdf", HIT, bank="sber")
    yield users
    identity.current.reset(ctx)


def define(rule=None, skill=None):
    rule = rule or dict(
        phrases=["физическим лицам"], require=["в Москве"], exclude=["архив"]
    )
    return skills.trial(
        skills.Trial(
            team="rko",
            bank="alfa",
            name="Комиссия в Москве",
            rule=rule,
            expected=TARGET,
            skill=skill,
        )
    )


def accept(r):
    return skills.activate(skills.Pick(skill=r["skill"], edition=r["edition"]))


def read(key):
    study = research.create(
        Request(question="Найти комиссию", skill=key, banks=["alfa"], steps=1)
    )["id"]
    assert research.once()
    row = research.details(study)
    assert row["status"] == "done" and row["spent"] == 0
    return row["outputs"][0]


def test_editor_proposes_lead_approves_only_verified_rule(team):
    identity.current.set(team["editor"])
    draft = define()
    result = draft["trial"]["score"]
    assert (
        result["documents"],
        result["positive"],
        result["errors"],
        result["precision"],
    ) == (2, 1, 0, 1)
    assert not research.recent()["skills"]
    with pytest.raises(identity.AccessError):
        accept(draft)
    identity.current.set(team["lead"])
    accept(draft)
    identity.current.set(team["observer"])
    assert research.recent()["skills"][0]["edition"] == 1
    output = read(draft["skill"])
    assert (
        output["items"][0]["text"] == HIT and output["items"][0]["location"] == "Стр. 3"
    )
    assert "marks" not in output
    with pytest.raises(identity.AccessError):
        define(skill=draft["skill"])
    identity.current.set(team["external"])
    assert skills.directory()["items"] == []
    with pytest.raises(identity.AccessError):
        read(draft["skill"])


def test_new_editions_compare_same_documents_rollback_and_regression_guard(team):
    a = define()
    accept(a)
    edition("https://alfabank.ru/later.pdf", HIT)
    key = a["skill"]
    poor = define(dict(phrases=["Перевод"]), key)
    score = poor["trial"]
    assert score["baseline"]["errors"] == 0 and score["score"]["errors"] == 1
    assert score["score"]["precision"] == 0.5 and score["score"]["documents"] == 2
    with pytest.raises(identity.AccessError):
        accept(poor)
    better = define(
        dict(phrases=["ПЕРЕВОД"], require=["в Москве"], section="Стр. 3"), key
    )
    assert better["trial"]["score"]["pages"] < better["trial"]["baseline"]["pages"]
    accept(better)
    assert read(key)["edition"] == 3
    accept(a)
    assert read(key)["edition"] == 1
    with identity_db.connect() as c:
        assert (
            c.one("SELECT * FROM trail WHERE event='skill.restore'")["subject"] == key
        )


def test_memory_reuses_known_successes_and_misses_but_new_text_invalidates_hints(team):
    draft = define()
    accept(draft)
    key = draft["skill"]
    before = read(key)
    after = read(key)
    assert before["items"] == after["items"]
    assert before["measured"]["pages"] == 6 and after["measured"]["pages"] == 1
    assert after["measured"]["reused"] == 2
    with store.LOCK:
        s = store.load()
        changed = next(d for d in s["docs"] if d["url"] == B)
        changed["textKey"] = store.save_text(changed["hash"], {"Стр. 1": HIT})
        store.commit(s)
    updated = read(key)
    assert updated["count"] == 2 and updated["measured"]["reused"] == 1
    with pytest.raises(identity.AccessError, match="контрольной"):
        define(skill=key)
    memory = skills.directory()["items"][0]["versions"][0]["memory"]
    assert memory["misses"] == 1 and memory["readings"] == 6
    skills.disable(skills.Disable(skill=key))
    assert skills.directory()["items"][0]["versions"][0]["memory"]["remembered"] == 0


def test_disable_during_execution_discards_late_output_and_memory(team):
    a = define()
    accept(a)
    key = a["skill"]
    uid = research.create(Request(question="Разбор", skill=key, steps=1))["id"]
    job = research.claim()
    result = research.apply_skill(*job)
    assert result["items"]
    skills.disable(skills.Disable(skill=key))
    research.complete(*job[:3], result)
    assert (
        research.details(uid)["status"] == "cancelled"
        and not research.details(uid)["outputs"]
    )
    with identity_db.connect() as c:
        assert not c.one("SELECT * FROM skill_memory")
    with pytest.raises(identity.AccessError):
        read(key)


def test_cannot_promote_two_competing_drafts_based_on_same_version(team):
    v1 = define()
    accept(v1)
    a = define(skill=v1["skill"])
    b = define(skill=v1["skill"])
    accept(a)
    with pytest.raises(identity.AccessError, match="изменилась"):
        accept(b)


def test_no_regex_or_instructions_from_documents(team):
    rule = rules.Rule(phrases=[r"^Перевод.*"])
    value = rules.execute(rules.Check(action="read", rule=rule, bank="alfa"))
    assert value["count"] == 0
    with pytest.raises(identity.AccessError):
        define(dict(phrases=["не существует"]), skill="f" * 32)


def test_viewer_losing_team_cannot_read_past_evidence_or_team_memory(team):
    a = define()
    accept(a)
    observer = team["observer"]
    identity.current.set(observer)
    task = research.create(
        Request(question="Найти комиссию", skill=a["skill"], steps=1)
    )
    assert task["parameters"]["banks"] == ["alfa"]
    assert research.once()
    assert HIT in str(research.details(task["id"]))
    identity.current.set(team["lead"])
    identity.membership("rko", observer.id, None)
    identity.current.set(observer)
    hidden = research.details(task["id"])
    assert hidden["partial"] and hidden["outputs"][0]["unavailable"]
    assert not hidden["report"]["sources"] and not hidden["report"]["highlights"]
    assert HIT not in str(hidden) and a["skill"] not in str(hidden)
    assert "measured" not in hidden["outputs"][0]
    assert not skills.directory()["items"] and not research.recent()["skills"]
