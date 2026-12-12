# 외국인 포지션 데일리

매 거래일 장 마감 후(한국 시간 18:10) 깃허브가 스스로 돌면서, 외국인의 코스피200 선물·옵션 포지션을 모아 계산하고, 그날의 대시보드 페이지를 새로 만듭니다. 보는 사람은 페이지 주소만 열면 됩니다.

- 외국인 수급: LS증권 OPEN API
- 미결제약정 확정값·위클리 옵션 보완: KRX OPEN API
- 해석 문장: 규칙으로 만들고, AI 키를 넣으면 AI가 종합 문장을 씀 (선택)

이 프로그램은 조회만 하고 주문은 하지 않습니다. 대시보드는 투자 판단을 돕는 참고 자료이며 매매 권유가 아닙니다.

---

## 1. 준비물

| 준비물 | 받는 곳 | 비고 |
| --- | --- | --- |
| 깃허브 계정 | github.com | 무료 |
| LS증권 OPEN API 앱키·시크릿키 | LS증권 홈페이지 > API 사용등록 | xingAPI 등록을 먼저 한 뒤 OPEN API 신청 |
| KRX OPEN API 인증키 | openapi.krx.co.kr | 키 발급 후 아래 3개 서비스를 각각 이용 신청 |
| (선택) AI API 키 | Claude 또는 OpenAI 개발자 콘솔 | 없으면 규칙 문장만 나옴 |

KRX에서 이용 신청할 서비스: 파생상품 > 선물 일별매매정보(주식선물 외), 파생상품 > 옵션 일별매매정보(주식옵션 외), 지수 > KOSPI 시리즈 일별시세정보.

키는 어떤 경우에도 채팅, 메일, 코드 파일에 붙여 넣지 마세요. 3번의 Secrets에만 넣습니다.

## 2. 저장소 만들기

1. 깃허브에서 New repository를 눌러 저장소를 만듭니다. 이름은 자유입니다(예: foreign-position-daily).
2. 이름은 짐작하기 어렵게 짓는 것을 권합니다(예: fpd-7k2q). 이 이름이 페이지 주소에 들어갑니다.
3. 공개 여부는 **Public**을 고릅니다. 깃허브 무료 계정에서 페이지를 쓰려면 Public이어야 합니다.
   - 페이지에는 비밀번호 같은 잠금이 없어서, 주소를 알거나 깃허브 프로필에서 저장소를 찾은 사람은 볼 수 있습니다.
   - 코드와 날짜별 데이터도 공개됩니다. 키는 Secrets에 있어 보이지 않습니다.
   - 검색엔진에는 나오지 않도록 페이지에 차단 설정(noindex)을 넣어 두었습니다.
4. 이 압축 파일을 풀고, 저장소 화면의 Add file > Upload files로 폴더 안의 모든 파일을 끌어다 놓고 Commit을 누릅니다.
5. 올린 뒤 저장소에 `.github/workflows/daily.yml`과 `.github/workflows/probe.yml`이 보이는지 확인합니다. 맥에서는 점(.)으로 시작하는 폴더가 숨겨져 빠질 수 있어요. 빠졌다면 Add file > Create new file에서 파일 이름 칸에 `.github/workflows/daily.yml`을 그대로 쓰고, 압축 파일 안의 같은 파일 내용을 붙여 넣습니다(probe.yml도 같은 방법).
6. `.env.example`은 키가 비어 있는 견본이라 같이 올려도 됩니다. 실제 키를 적은 `.env`는 올리지 않습니다.

## 3. 키 넣기 (Secrets)

저장소의 Settings > Secrets and variables > Actions > New repository secret에서 아래 이름 그대로 하나씩 만듭니다.

| 이름 | 값 |
| --- | --- |
| `LS_APP_KEY` | LS증권 앱키 |
| `LS_APP_SECRET` | LS증권 시크릿키 |
| `KRX_API_KEY` | KRX 인증키 |
| `AI_API_KEY` | (선택) AI 키 |

AI를 쓰면 같은 화면의 Variables 탭에서 `AI_PROVIDER`(claude 또는 openai)와, 필요하면 `AI_MODEL`을 만듭니다.

## 4. 페이지 켜기 (GitHub Pages)

1. 저장소의 Settings > Pages > Build and deployment에서 Source는 Deploy from a branch, Branch는 `main`, 폴더는 `/docs`로 고르고 Save를 누릅니다.
2. 1~2분 뒤 같은 화면 위쪽에 `https://아이디.github.io/저장소이름/` 주소가 나타납니다. 처음에는 12/10 샘플 화면이 보입니다.
3. 볼 사람에게는 이 주소를 보냅니다. 저장소 주소(github.com/...)를 보내면 코드 목록이 보이니 주의합니다.
4. 이후 매일 결과가 저장될 때마다 같은 주소의 화면이 바뀝니다. 바로 안 바뀌어 보이면 새로고침합니다.

## 5. 처음 점검 (꼭 한 번)

증권사 응답의 일부 값(투자자 구분 코드, 위클리 옵션 조회 방식, KRX 필드 이름)은 실제 응답을 한 번 봐야 확정할 수 있어서 `config.json`에 `확인필요`로 표시해 두었습니다.

1. 장이 열린 날 저녁에 Actions 탭 > 처음 점검 (API 응답 확인) > Run workflow를 누릅니다.
2. 끝나면 그 실행 화면 아래 Artifacts의 `probe`를 내려받아 풉니다. 각 API 응답 원본이 들어 있고 키는 들어 있지 않습니다.
3. 확인할 것
   - `t1665_futures.json`, `t1665_call.json`, `t1665_put.json`: 응답이 비어 있지 않은지, 외국인 값이 어느 필드인지(`sv_17`, `sa_17` 기본값). 비어 있으면 `config.json`의 `investor.targets`의 market·upcode를 바꿔야 합니다.
   - `t2301_*`: 구분값(blank, W, M, G)별 응답 중 위클리 옵션이 나오는 것이 있으면 그 값을 `option_board.weekly_thu_gubun` 등에 넣습니다. 없으면 비워 두세요. 위클리는 KRX 전일 확정값으로 채워집니다.
   - `krx_options_*.json`: 상품명·종목명 필드 이름이 `config.json`의 `krx.fields`와 맞는지.
4. 어렵다면 이 파일들을 Claude에게 보여 주고 `config.json`을 맞춰 달라고 하면 됩니다. 키가 들어 있지 않아 공유해도 안전합니다.

## 6. 첫 실행과 매일 실행

- Actions 탭 > 장 마감 후 리포트 > Run workflow로 한 번 직접 돌려 봅니다. 초록색 체크가 뜨면 페이지가 그날 데이터로 바뀝니다.
- 이후 평일 18:10에 자동으로 돕니다. 깃허브 예약 실행은 몇 분에서 수십 분 늦을 수 있습니다.
- 휴장일에는 아무것도 하지 않고 끝납니다. `config.json`의 `holidays`에 다음 해 휴장일을 넣어 두면 만기일 계산이 정확해집니다.
- 지난 날짜를 다시 만들려면 Run workflow의 날짜 칸에 YYYYMMDD를 넣습니다.

## 7. 화면에서 보이는 것

- 맨 위 제목: 그날의 결론 한 줄 (AI가 있으면 AI, 없으면 규칙 문장)
- 판정 카드: AI 판정과 규칙 판정, 둘이 다르면 "판정 다름"
- 선물 누적 금액·일별 순매수, 평균단가·평가익·최근 3일
- 지수 레벨 지도: 평균단가, 미결 집중, 벽(외국인 신규 매도가 확인된 경우만)
- 옵션 행사가별 미결제: 월물·위클리 목·위클리 월 슬라이드
- 외국인 옵션 포지션 성격: 신규 매수·환매수·신규 매도·전매도
- 하단: 미확인 항목, 적중률(20거래일 이후)

벽은 외국인 신규 매도로 쌓인 미결만 뜻합니다. 방향을 모르면 "미결 집중"으로만 표시합니다.

## 8. 파일 구조

```
app/            프로그램 (수집 collect, 계산 calc, 판정·문장 report, AI ai, 실행 main)
prompts/        AI 지시문 (버전을 바꿀 때는 새 파일로 만들고 config.json의 prompt_file 변경)
config.json     설정값과 임계값
data/           날짜별로 쌓이는 저장 파일 (지우면 기록이 사라짐)
docs/           대시보드 페이지(index.html), 매일 바뀌는 report.json
.github/        자동 실행 설정
```

## 9. 문제가 생겼을 때

| 증상 | 확인할 곳 |
| --- | --- |
| Actions가 빨간 X로 실패 | 실패한 실행을 눌러 로그 마지막 줄을 봅니다. 저장소 주인에게 메일도 갑니다. |
| "환경 변수 … 비어 있어요" | 3번 Secrets 이름이 정확한지 |
| 투자자 조회 실패, 외국인 값이 비어 있음 | 5번 처음 점검으로 `investor` 설정 확인 |
| 계속 접속 시간 초과 | 해외 깃허브 서버에서 증권사 접속이 막혔을 수 있음. 국내 서버나 내 컴퓨터에서 `.env`로 실행 필요 |
| 페이지가 안 바뀜 | Pages 설정(4번), 실행 성공 여부, 브라우저 새로고침 |
| 하단에 "검사 탈락" | AI 답에 입력에 없는 숫자가 있어 규칙 문장으로 대체됨. 정상 동작 |

## 10. 내 컴퓨터에서 돌려 보기 (선택)

```
pip install -r requirements.txt
python -m app.main --sample   # 키 없이 샘플 화면 만들기
cp .env.example .env          # .env에 키를 넣은 뒤
python -m app.main --probe    # 응답 확인
python -m app.main            # 정규 실행
```

`docs` 폴더에서 `python -m http.server`를 실행하고 브라우저로 http://localhost:8000 을 열면 화면을 볼 수 있습니다.
