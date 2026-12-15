# 주간보고 확정 알림 · n8n 시연

보고서가 확정되면 ProcessAX가 설정한 주소로 `POST` 요청을 보낸다. 전달 대상 데이터는 이벤트 ID, 보고서 ID, 보고 기간과 접수·검토 처리·승인 대기 건수다. 수신 화면에서 `event_id`와 수치가 대응하는지 확인할 수 있다.

## Windows에서 연결하기

1. Node.js가 설치된 PowerShell에서 `npx n8n`을 실행하고 [n8n](http://localhost:5678)을 연다. 첫 실행이라면 로컬 계정 설정을 마친다. [n8n npm 설치 가이드](https://docs.n8n.io/hosting/installation/npm/)
2. 기존 저장소의 `docs/n8n_weekly_webhook.json`을 **Import from File**로 가져온다. **Receive Finalized Report** 노드에 표시된 **Test URL**을 복사한다. 로컬 기본 주소에선 `http://localhost:5678/webhook-test/processax-weekly-report` 형식이다. [Webhook 노드 가이드](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.webhook/)
3. 저장소의 `.env`에 `OPS_WEEKLY_WEBHOOK_URL=<복사한 Test URL>`을 추가한다. n8n에서 Header Auth를 설정한 경우 `Authorization`에 `Bearer <토큰>`을 지정하고 `.env`의 `OPS_WEEKLY_WEBHOOK_TOKEN`에는 토큰 본문을 입력한다. ProcessAX 서버를 재시작한다.
4. n8n에서 **Listen for test event**를 누른 뒤 ProcessAX에서 보고서를 확정한다. 이미 확정한 보고서라면 **알림 보내기**를 누른다. n8n 노드 실행 결과에서 집계 요약을 확인하고, ProcessAX에서 **전달 완료**를 확인한다. 상시 수신 시에는 워크플로를 게시한 뒤 Production URL을 사용한다.

수신 테스트 URL의 청취가 끝났거나 n8n이 중지된 경우 **전달 실패**를 표시한다. n8n을 다시 실행하거나 테스트 이벤트 청취를 켠 다음 **알림 다시 보내기**를 사용한다.

## 동작과 검증 기준

- 보고서 확정과 알림 대기 기록은 한 DB 트랜잭션에 저장된다. 네트워크 호출은 커밋 후 실행하고, 받은 결과는 별도로 저장한다. 보고서를 여러 번 조회해도 같은 확정 자료가 표시된다.
- DB에서 전송 시도를 한 요청만 확보할 수 있다. 수신 서버에 2xx가 확인된 보고서는 같은 버튼이나 API를 반복 호출해도 추가 전송하지 않는다. 실패한 뒤 수동으로 재시도할 때는 같은 `event_id`를 본문과 `Idempotency-Key` 헤더에 사용한다. 수신 측이 응답 전에 작업을 끝냈다가 연결이 끊긴 경우, 수신 측에서 이 키를 사용해 후속 작업이 중복되는 것을 막을 수 있다.
- 연결이 끊겨 전송 중으로 남은 경우 30초 뒤 **알림 다시 보내기**로 시도를 복구할 수 있다. 다운로드 화면과 PDF는 확정본의 수치·문장·근거를 계속 표시한다.
- 포함된 n8n 워크플로는 수신한 집계를 한 문장으로 변환해 응답한다. 연동 실습은 가상 요청의 집계로 진행한다.
