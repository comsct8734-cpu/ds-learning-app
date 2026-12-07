# 데이터 과학 학습 앱 (Streamlit)

회귀 · 군집 · 연관 분석을 **개념 학습 → 시뮬레이터 → 오렌지3 실습** 순서로 배우는 고등학교 데이터 과학 수업용 앱입니다.
학생별 학습 기록은 구글 시트에 저장되고, 교사는 앱 안에서 기록을 확인하고 점수와 피드백을 남깁니다.

## 주요 기능

| 구분 | 내용 |
|---|---|
| 개념 학습 | 회귀 8쪽, 군집 7쪽, 연관 6쪽. 개념 하나에 한 쪽씩, 생활 예시와 직접 조작해 보는 시뮬레이션이 들어 있습니다 (회귀는 통계적 회귀, kNN, 의사결정트리 비교 포함) |
| 오렌지3 실습 | 실습마다 한 쪽. 완성된 워크플로 그림, 위젯을 누르면 나오는 설정 화면, 단계별 체크리스트, 쓸 내용이 계속 보이는 결과 해석 칸 |
| 스스로 확인 | 쪽마다 확인 문제와 이해도 자기 평가가 있습니다. 확인 문제를 모두 맞혀야 다음 쪽이 열립니다(틀리면 해설을 읽고 다시 풀기) |
| 수학 기호 도움말 | Σ, x̄, ȳ, ŷ 같은 기호를 누르면 뜻이 뜨고, 쪽마다 아래에 기호 설명 칸이 있습니다 |
| 학습 기록 | 확인 문제 답과 시도 횟수, 자기 평가, 결과 해석, 퀴즈, Reflection, 챗봇 질문이 학생별로 저장됩니다 |
| AI 학습 도우미 | 모든 화면 오른쪽 아래 버튼. 학생이 보고 있는 쪽의 내용을 바탕으로 답합니다 (Claude 또는 Gemini) |
| 교사 화면 | 학생별 요약표, 결과 해석 채점(0~3점)과 피드백, AI 피드백 초안, 종합 점수, CSV 내려받기 |
| 체험 계정 | test01~test03. 학생 화면을 직접 체험하고, 교사 화면에서 기록을 초기화할 수 있습니다 |

## 폴더 구성

```
app.py                         로그인, 기록 처리, 화면 배치
lib/config.py                  설정(secrets) 읽기, 체험 계정 정의
lib/store.py                   구글 시트 저장소(배포용) / 로컬 파일 저장소(시험용)
lib/llm.py                     학습 챗봇, AI 피드백 초안 (Claude, Gemini)
lib/teacher.py                 교사 화면
components/learning/index.html 학습 화면 전체(개념, 시뮬레이터, 오렌지3 실습, 퀴즈, 챗봇 창)
components/learning/chart.umd.js 그래프 라이브러리(Chart.js 4.4.1)
.streamlit/secrets.toml.example 설정 예시
```

## 1. 내 컴퓨터에서 바로 실행해 보기

```bash
pip install -r requirements.txt
streamlit run app.py
```

설정 파일이 없어도 실행됩니다. 이때 기록은 `data/store.json`에 저장됩니다.

- 마스터 교사 로그인: 비밀번호 `master1234`
- 체험 학생 계정: test01, test02, test03 / PIN `1111`

두 기본값은 배포 전에 반드시 secrets에서 바꾸세요.

## 2. 구글 시트 연결 (학생 기록 저장)

기록용 시트는 이미 만들어 두었습니다: [데이터 과학 학습 앱 학습 기록](https://docs.google.com/spreadsheets/d/18N2mmcnzpQOEW77qVukoks7aox4ISF07Qeg07At47sQ/edit)
앱이 처음 연결될 때 `records`, `feedback`, `users` 탭과 머리글을 스스로 만듭니다.

1. [Google Cloud 콘솔](https://console.cloud.google.com/)에서 새 프로젝트를 만듭니다.
2. **API 및 서비스 → 라이브러리**에서 `Google Sheets API`와 `Google Drive API`를 사용 설정합니다.
3. **IAM 및 관리자 → 서비스 계정**에서 서비스 계정을 만들고, **키 → 키 추가 → JSON**으로 키 파일을 받습니다.
4. 기록용 시트의 **공유**에서 서비스 계정 이메일(`...@...iam.gserviceaccount.com`)을 **편집자**로 추가합니다.
   - 학교 Google Workspace에서 외부 공유가 막혀 있으면 공유가 거부될 수 있습니다. 이때는 정보부(관리자)에 서비스 계정 공유 허용을 요청하거나, 개인 구글 계정의 시트를 쓰세요.
5. 받은 JSON 내용을 secrets의 `[gcp_service_account]`에 옮겨 적습니다.

구글 시트 API는 분당 쓰기 횟수 제한이 있어서, 앱은 여러 학생의 기록을 4초 정도 모았다가 한 번에 씁니다.

## 3. 학교 구글 계정 로그인

1. Google Cloud 콘솔 **API 및 서비스 → OAuth 동의 화면**에서 사용자 유형을 **내부**로 만듭니다. 내부로 하면 학교 도메인 계정만 로그인할 수 있습니다.
2. **사용자 인증 정보 → OAuth 클라이언트 ID → 웹 애플리케이션**을 만들고, 승인된 리디렉션 URI에 아래 두 주소를 넣습니다.
   - `https://<내-앱-이름>.streamlit.app/oauth2callback`
   - `http://localhost:8501/oauth2callback` (내 컴퓨터에서 시험할 때)
3. 클라이언트 ID와 보안 비밀을 secrets의 `[auth]`에 넣고, `cookie_secret`에는 아무 긴 무작위 문자열을 넣습니다.
4. `[app]`의 `teacher_emails`에 넣은 계정은 교사 화면으로, 나머지 계정은 학생 화면으로 들어갑니다. 학생은 처음 한 번 학번과 이름을 입력합니다.

## 4. 학습 챗봇 API 키

둘 중 하나만 넣어도 되고, 둘 다 넣으면 `chat_provider`로 고릅니다(`auto`는 Claude 우선).

- Claude: [Anthropic Console](https://console.anthropic.com/)에서 API 키 발급 → `ANTHROPIC_API_KEY`
- Gemini: [Google AI Studio](https://aistudio.google.com/)에서 API 키 발급 → `GEMINI_API_KEY`

모델 이름은 `claude_model`, `gemini_model`에서 바꿀 수 있습니다. 학생 질문과 답변은 학습 기록에 남아 교사가 볼 수 있으므로, 수업 전에 학생에게 안내해 주세요.

## 5. GitHub와 Streamlit Community Cloud 배포

1. 이 폴더를 GitHub 저장소에 올립니다. `.streamlit/secrets.toml`과 `data/`는 `.gitignore`에 들어 있어 올라가지 않습니다.
2. [share.streamlit.io](https://share.streamlit.io)에서 **Create app → 저장소 선택 → Main file: `app.py`**로 배포합니다.
3. 앱 **Settings → Secrets**에 `secrets.toml.example`을 채운 내용을 붙여 넣습니다.
4. 배포된 주소를 OAuth 리디렉션 URI(3단계)에 넣었는지 확인합니다.
5. 교사로 로그인해 **설정 점검** 탭에서 모든 항목이 ✅인지 확인합니다.

## 학습 화면 고치기

학습 화면은 `components/learning/index.html` 한 파일입니다. 문구나 확인 문제를 바꾸려면 이 파일을 편집하면 됩니다.

- 확인 문제: 파일 안에서 `const CHECKS =`를 찾습니다. `['c', 질문, [보기들], 정답 번호(0부터), 해설]` 또는 `['n', 질문, 정답 숫자, 허용 오차, 해설]` 형식입니다.
- 챗봇 지침: `lib/llm.py`의 `TUTOR_RULES`
- 결과 해석 채점 기준(AI 초안용): `lib/llm.py`의 `FEEDBACK_RULES`
