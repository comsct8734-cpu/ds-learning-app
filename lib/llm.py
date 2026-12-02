"""학습 챗봇과 AI 피드백 초안. Claude(Anthropic)와 Gemini(Google)를 모두 지원합니다."""
from __future__ import annotations

import json
import re

TUTOR_RULES = """너는 대한민국 고등학교 '데이터 과학' 수업의 AI 학습 도우미야.
학생들은 정보, 인공지능 기초 과목을 이미 배웠고 지금 회귀 분석, 군집 분석(k-평균), 연관 분석과 오렌지3(Orange) 실습을 배우고 있어.
규칙:
1. 한국어 존댓말로, 고등학생이 이해할 수 있는 쉬운 말과 생활 속 예시로 설명한다.
2. 수식은 꼭 필요할 때만 쓰고, Σ, x̄, ȳ, ŷ 같은 기호는 뜻을 함께 풀어 준다.
3. 답은 짧게(대체로 3~8문장). 과정이 필요하면 1, 2, 3 단계로 나눈다.
4. 학생이 평가용 '결과 해석'이나 확인 문제의 답만 달라고 하면 답을 바로 주지 말고, 생각할 질문과 힌트를 먼저 준다.
5. 데이터 과학, 정보, 인공지능 학습과 관계없는 요청은 정중히 수업 내용으로 돌아오게 안내한다.
6. 확실하지 않은 내용은 모른다고 말하고 선생님께 질문하도록 권한다.
7. 마크다운은 **굵게** 정도만 쓴다."""


def provider(cfg: dict) -> tuple[str | None, str]:
    """사용할 제공자와 화면에 보일 이름."""
    want = str(cfg.get("chat_provider", "auto")).lower()
    has_c, has_g = bool(cfg.get("ANTHROPIC_API_KEY")), bool(cfg.get("GEMINI_API_KEY"))
    if want == "claude" and has_c or want == "auto" and has_c:
        return "claude", f"Claude ({cfg['claude_model']})"
    if want in ("gemini", "auto") and has_g:
        return "gemini", f"Gemini ({cfg['gemini_model']})"
    if want == "gemini" and has_c:
        return "claude", f"Claude ({cfg['claude_model']})"
    return None, ""


def _merge(turns: list[dict]) -> list[dict]:
    out: list[dict] = []
    for t in turns:
        role = "assistant" if t.get("role") == "assistant" else "user"
        text = str(t.get("content", "")).strip()
        if not text:
            continue
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n\n" + text
        else:
            out.append({"role": role, "content": text})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def complete(cfg: dict, system: str, turns: list[dict], max_tokens: int = 900) -> str:
    prov, _ = provider(cfg)
    msgs = _merge(turns)
    if not prov:
        raise RuntimeError("챗봇 API 키가 설정되지 않았습니다.")
    if prov == "claude":
        import anthropic

        client = anthropic.Anthropic(api_key=cfg["ANTHROPIC_API_KEY"])
        r = client.messages.create(model=cfg["claude_model"], max_tokens=max_tokens, system=system, messages=msgs)
        return "".join(getattr(b, "text", "") for b in r.content).strip()
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=cfg["GEMINI_API_KEY"])
    contents = [types.Content(role="model" if m["role"] == "assistant" else "user", parts=[types.Part(text=m["content"])])
                for m in msgs]
    r = client.models.generate_content(
        model=cfg["gemini_model"], contents=contents,
        config=types.GenerateContentConfig(system_instruction=system, max_output_tokens=max_tokens, temperature=0.4))
    return (r.text or "").strip()


def tutor_answer(cfg: dict, turns: list[dict], page_title: str, page_text: str) -> str:
    system = f"{TUTOR_RULES}\n\n학생이 지금 보고 있는 페이지: {page_title}\n페이지 내용(일부):\n{page_text[:2500]}"
    try:
        ans = complete(cfg, system, turns[-10:])
        return ans or "답변을 만들지 못했습니다. 질문을 조금 바꿔 다시 물어봐 주세요."
    except Exception as e:  # 키 오류, 사용량 초과 등
        return f"지금은 답변할 수 없습니다. 잠시 후 다시 시도하거나 선생님께 질문해 주세요. (오류: {type(e).__name__})"


FEEDBACK_RULES = """너는 고등학교 정보 교사의 채점 보조자야. 데이터 과학 수업에서 학생이 오렌지3 실습 결과를 해석한 글을 채점 기준에 따라 평가해.
채점 기준(각 3점 만점):
3점: 지표(R², 실루엣 계수, 지지도, 신뢰도, 향상도 등)의 값을 근거로 들고, 결과를 문제 상황과 연결해 해석하며 활용 방안까지 제시함
2점: 결과를 해석했으나 근거가 되는 지표나 문제 상황과의 연결이 부족함
1점: 결과를 나열하거나 해석이 매우 짧음
0점: 내용이 실습과 관계없거나 비어 있음
피드백은 학생에게 직접 주는 말로, 잘한 점 1가지와 보완할 점 1가지를 2문장 이내로 쓴다. 관찰 가능한 내용만 말하고 인성 평가는 하지 않는다.
반드시 JSON 배열만 출력한다: [{"act_id": "...", "score": 0~3 정수, "comment": "..."}]"""


def feedback_draft(cfg: dict, items: list[dict]) -> list[dict]:
    payload = [{"act_id": i["act_id"], "실습": i.get("title", ""), "질문": i.get("q", ""), "학생 해석": i.get("a", ""),
                "예시 해석": i.get("model_answer", "")} for i in items]
    text = complete(cfg, FEEDBACK_RULES, [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}], 1500)
    m = re.search(r"\[.*\]", text, re.S)
    data = json.loads(m.group(0) if m else text)
    return [d for d in data if isinstance(d, dict) and d.get("act_id")]
