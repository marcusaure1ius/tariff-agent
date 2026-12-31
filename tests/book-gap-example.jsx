import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import { Gap, GapPanel } from "../src/Monitoring";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";

const earlier = {
  reason: "earlier",
  lastCheckedDay: "2026-12-30",
  services: ["payment", "monthly"],
};
const examples = [
  { referenceGap: earlier },
  { referenceGap: { reason: "unconfirmed", services: ["payment"] } },
  {
    referenceGap: { reason: "otherDay", services: ["payment"] },
    filters: { as_of: "2026-12-28" },
  },
  { referenceGap: earlier, service: "cash" },
  { referenceGap: earlier, counts: { conflict: 1 } },
  { referenceGap: earlier, other: true },
  {
    referenceGap: {
      reason: "earlier",
      lastCheckedDay: "invalid",
      services: ["payment"],
    },
  },
  {},
  { referenceGap: { ...earlier, reason: "not-supported" } },
];
function Example() {
  const [panel, show] = useState(null);
  const [opened, go] = useState([]);
  const context = {
    db: {
      checks: {
        demo: {
          freshness: {
            tariffs: {
              attemptedAt: "2026-12-30T17:48:13+03:00",
              lastSuccess: "2026-12-30T17:48:13+03:00",
              errors: 0,
              deferred: 0,
            },
          },
        },
      },
      banks: { demo: ["Тест"] },
      services: { payment: ["Платёж"], cash: ["Внесение"] },
    },
    bankName: () => "Тест",
    show,
    go: (...args) => go(args),
    close: () => show(null),
  };
  return (
    <Context.Provider value={context}>
      <output>{opened.join(" ")}</output>
      <div className="ratesGrid">
        <table className="matrix">
          <tbody>
            {examples.map((data, i) => (
              <tr key={i}>
                <td>
                  <Gap
                    bank="demo"
                    service="payment"
                    filters={{ as_of: "2026-12-31", region: "Казань" }}
                    {...data}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {panel && <GapPanel {...panel} />}
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Example />);
