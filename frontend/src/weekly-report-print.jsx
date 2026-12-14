import React from 'react'
import {createPortal} from 'react-dom'
import './weekly-report-print.css'

export function WeeklyReportPrint({report, groups, outcomes, provider, formatTime, formatEvent}) {
  const {review, draft, evidence} = report
  return createPortal(<article className="weekly-print" aria-label="인쇄용 주간보고 확정본">
    <header>
      <h1>장비 운영 주간보고 확정본</h1>
      <p className="print-period">{report.week_start} ~ {report.week_end} (한국시간)</p>
      <dl className="print-meta">
        <div><dt>확정</dt><dd>{review.finalized_name} · {formatTime(review.finalized_at)}</dd></div>
        <div><dt>집계 스냅샷 생성</dt><dd>{formatTime(review.created_at)}</dd></div>
      </dl>
    </header>

    <section>
      <h2>운영 집계</h2>
      <dl className="print-metrics">
        {groups.map(([key, label])=><div key={key}><dt>{label}</dt><dd>{report.counts[key]}건</dd></div>)}
      </dl>
      <p className="print-outcomes">{outcomes.map(([key, label])=>`${label} ${report.outcomes[key]}건`).join(' · ')}</p>
    </section>

    <section>
      <h2>후속 조치{provider && <small> ({provider} · 담당자 확정)</small>}</h2>
      {draft?.actions.length ? draft.actions.map(action=><div key={action.topic} className="print-action">
        <h3>{action.label} {action.count}건</h3>
        <p className="print-text">{action.text}</p>
        {action.sources.map(source=><blockquote key={source.ref}>
          <p className="print-reference">{source.document} · {source.heading} · {source.ref}</p>
          <p className="print-text">{source.excerpt}</p>
        </blockquote>)}
        <ul className="print-events">{action.events.map(event=><li key={event.id}>
          근거 요청 {event.request_id}<br/>{formatEvent(event)}
        </li>)}</ul>
      </div>) : <p>후속 조치가 필요한 요청이 없습니다.</p>}
    </section>

    <section>
      <h2>담당자 검토</h2>
      <p className="print-text">{review.note || '등록된 검토 메모가 없습니다.'}</p>
    </section>

    <section>
      <h2>감사 이력 근거</h2>
      {groups.map(([key, label])=><div className="print-evidence" key={key}>
        <h3>{label} {report.counts[key]}건</h3>
        {evidence[key].length > 0 && <ul className="print-events">{evidence[key].map(event=><li key={event.id}>
          요청 {event.request_id}<br/>{formatEvent(event)}
        </li>)}</ul>}
      </div>)}
    </section>
  </article>, document.body)
}
