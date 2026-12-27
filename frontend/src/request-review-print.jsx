import React from 'react'
import {createPortal} from 'react-dom'
import './report-print.css'

export function RequestReviewPrint({detail, choices, labels, formatTime}) {
  const {analysis} = detail
  const {intent, inventory, policy_refs: appliedRefs = []} = analysis
  const decision = detail.audit?.find(event=>event.event===detail.status)
  const inventoryCheck = decision?.metadata?.inventory_check
  const applied = analysis.evidence.filter(source=>appliedRefs.includes(source.ref))
  const sources = applied.length ? applied : analysis.evidence
  return createPortal(<article className="report-print" aria-label="인쇄용 장비 요청 검토서">
    <header>
      <h1>장비 요청 검토서</h1>
      <p className="print-period">요청 ID {detail.id}</p>
      <dl className="print-meta">
        <div><dt>처리 결과</dt><dd>{labels[detail.status]}</dd></div>
        <div><dt>검토 담당자</dt><dd>{detail.reviewer_name || '기록 없음'}</dd></div>
        <div><dt>처리 시각</dt><dd>{formatTime(decision?.created_at ?? detail.updated_at)} (한국시간)</dd></div>
      </dl>
    </header>
    <section>
      <h2>요청 내용</h2>
      <p className="print-text">{detail.question}</p>
      <p>{choices.sites[intent.site]} · {choices.items[intent.sku]} · {intent.quantity}개</p>
    </section>
    <section>
      <h2>처리 제안과 재고 근거</h2>
      <p>분석 당시 제안 <strong>{labels[analysis.route]}</strong> · {analysis.message}</p>
      <dl className="print-meta">
        <div><dt>요청 분석 시 가용</dt><dd>{inventory ? inventory.available+'개' : '조회 기록 없음'}</dd></div>
        {inventoryCheck && <>
          <div><dt>승인 직전 가용</dt><dd>{inventoryCheck.available_before == null ? '재고 항목 없음' : inventoryCheck.available_before+'개'}</dd></div>
          <div><dt>처리 직후 가용</dt><dd>{inventoryCheck.available_after == null ? '재고 항목 없음' : inventoryCheck.available_after+'개'}</dd></div>
        </>}
        {!inventoryCheck && ['reserved','stock_conflict'].includes(detail.status) &&
          <div><dt>승인 직전 가용</dt><dd>당시 기록 없음</dd></div>}
      </dl>
      {detail.status==='stock_conflict' && inventoryCheck?.available_before != null &&
        <p className="print-outcomes">승인 직전 가용 {inventoryCheck.available_before}개가 요청 {intent.quantity}개보다 적어 예약을 보류했습니다.</p>}
    </section>
    <section>
      <h2>{applied.length ? '적용 규정' : '분석에서 확인한 규정'}</h2>
      {sources.length ? sources.map(source=><blockquote key={source.ref}>
        <p className="print-reference">{source.document} · {source.heading} · v{source.version} · {source.ref}</p>
        <p className="print-text">{source.excerpt}</p>
      </blockquote>) : <p>기록된 규정이 없습니다.</p>}
    </section>
    <section>
      <h2>담당자 검토 메모</h2>
      <p className="print-text">{detail.review_note || '등록된 검토 메모가 없습니다.'}</p>
      {decision && <p className="print-outcomes">감사 이벤트 {decision.id}</p>}
    </section>
  </article>, document.body)
}
