import React from "react";
import { day } from "./placementModel";
import "./termOptions.css";

export function TermOptions({ notice }) {
  const { termBands: bands, bandSelection: selection, appliesFrom } = notice;
  const current = bands[selection?.index];
  return (
    <div className="plGrid plOptions">
      <p>
        С {day(appliesFrom)} годовая ставка зависит от срока и опции досрочного
        закрытия.
      </p>
      {selection?.note && <p className="plCampaign">{selection.note}</p>}
      {current && (
        <div className="plActiveBand">
          <div>
            <span>Срок в днях</span>
            <b>{selection.days}</b>
          </div>
          <div>
            <span>Без опции</span>
            <b>{current.standard}%</b>
          </div>
          <div>
            <span>С опцией</span>
            <b>{current.withOption}%</b>
          </div>
        </div>
      )}
      <p className="savMeta">
        При фактическом досрочном закрытии банк указывает {notice.onClosure}%
        годовых.
      </p>
      <details>
        <summary>Все сроки и ставки · {bands.length} диапазонов</summary>
        <div className="plScroll" tabIndex={0}>
          <table
            className="plTable"
            aria-label="Ставки по сроку и опции закрытия"
          >
            <thead>
              <tr>
                <th scope="col">Срок в днях</th>
                <th scope="col">Без опции</th>
                <th scope="col">С опцией</th>
              </tr>
            </thead>
            <tbody>
              {bands.map((row, index) => (
                <tr
                  key={row.first}
                  aria-current={index === selection?.index ? "true" : undefined}
                >
                  <th scope="row">
                    {row.first}–{row.last}
                  </th>
                  <td>{row.standard}%</td>
                  <td>{row.withOption}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
