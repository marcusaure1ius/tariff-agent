import React, { useEffect, useState } from "react";
import "./test-build.css";

export default function TestBuild() {
  const [build, setBuild] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/build", { signal: controller.signal, cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((v) => {
        if (v?.test) setBuild(v);
      })
      .catch(() => {});
    return () => controller.abort();
  }, []);
  return build ? (
    <div className="testBuild" aria-label="Тестовый контур">
      <b>Тест</b>
      <span>
        {build.version} · {build.commit}
      </span>
    </div>
  ) : null;
}
