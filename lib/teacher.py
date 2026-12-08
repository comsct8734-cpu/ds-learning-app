"""교사 화면: 학생 기록 관리, 채점과 피드백, 체험 계정, 설정 점검."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from . import llm
from .config import DEFAULT_MASTER_PASSWORD, DEFAULT_TEST_PIN, TEST_ACCOUNTS, google_login_ready, sheets_cfg
from .store import as_bool, latest_items

ss = st.session_state


def _num(v):
    try:
        return float(v)
    except Exception:
        return None


def build_summary(records, users, feedback, include_test=True) -> pd.DataFrame:
    by_user: dict[str, list] = {}
    for r in records:
        by_user.setdefault(r["user_key"], []).append(r)
    umap = {u["user_key"]: u for u in users}
    fb_total = {f["user_key"]: f for f in feedback if f.get("act_id") == "_overall"}
    rows = []
    keys = set(by_user) | {u["user_key"] for u in users if u.get("role") == "student"}
    for k in keys:
        rs = by_user.get(k, [])
        u = umap.get(k, {})
        is_test = as_bool(u.get("is_test")) or k.startswith("test:") or any(as_bool(r.get("is_test")) for r in rs[:1])
        if not include_test and is_test:
            continue
        if k == "master" or u.get("role") == "teacher":
            continue
        items = latest_items(rs)
        chk = [i for i in items.values() if i["type"] == "개념 확인"]
        quiz = [i for i in items.values() if i["type"] == "퀴즈" and i["extra"].get("total")]
        rows.append({
            "user_key": k,
            "학번": u.get("student_id") or (rs[-1].get("student_id") if rs else ""),
            "이름": u.get("name") or (rs[-1].get("name") if rs else ""),
            "체험": "체험" if is_test else "",
            "개념 확인(해결)": sum(1 for i in chk if i["ok"]),
            "첫 시도 정답률": round(sum(1 for i in chk if i["first_ok"]) / len(chk) * 100) if chk else None,
            "개념 이해 자기평가": round(sum(i["level"] or 0 for i in items.values() if i["type"] == "자기 평가") /
                                 max(1, sum(1 for i in items.values() if i["type"] == "자기 평가")), 2) if any(i["type"] == "자기 평가" for i in items.values()) else None,
            "결과 해석 제출": sum(1 for i in items.values() if i["type"] == "결과 해석"),
            "퀴즈 평균(%)": round(sum(i["extra"]["score"] / i["extra"]["total"] for i in quiz) / len(quiz) * 100) if quiz else None,
            "챗봇 질문": sum(1 for r in rs if r.get("type") == "챗봇 질문"),
            "탭 이탈": sum(1 for r in rs if r.get("type") == "집중 경고"),
            "최근 활동": max((r.get("timestamp", "") for r in rs), default=u.get("last_seen", "")),
            "총점": fb_total.get(k, {}).get("score", ""),
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(["체험", "학번", "이름"]).reset_index(drop=True)
    return df


def student_detail(store, cfg, me, key, name):
    rs = store.records(key)
    items = latest_items(rs)
    fbs = {f["act_id"]: f for f in store.feedback(key)}
    st.markdown(f"#### {name}")
    t1, t2, t3, t4 = st.tabs(["결과 해석 채점", "개념 확인과 자기 평가", "퀴즈 · Reflection", "챗봇 질문"])

    with t1:
        revs = [i for i in items.values() if i["type"] == "결과 해석"]
        if not revs:
            st.info("아직 제출한 결과 해석이 없습니다.")
        else:
            draft = ss.get(f"draft_{key}", {})
            df = pd.DataFrame([{
                "act_id": i["act_id"], "실습": i["title"], "학생 해석": i["a"],
                "점수(0~3)": _num(draft.get(i["act_id"], {}).get("score", fbs.get(i["act_id"], {}).get("score"))),
                "피드백": draft.get(i["act_id"], {}).get("comment", fbs.get(i["act_id"], {}).get("comment", "")),
            } for i in revs])
            ed = st.data_editor(df, key=f"ed_{key}", hide_index=True, use_container_width=True,
                                column_config={"act_id": None, "학생 해석": st.column_config.TextColumn(width="large", disabled=True),
                                               "실습": st.column_config.TextColumn(disabled=True),
                                               "점수(0~3)": st.column_config.NumberColumn(min_value=0, max_value=3, step=1),
                                               "피드백": st.column_config.TextColumn(width="large")})
            c1, c2 = st.columns(2)
            prov, pname = llm.provider(cfg)
            if c1.button(f"AI 피드백 초안 만들기{' · ' + pname if prov else ''}", disabled=not prov, key=f"ai_{key}",
                         help=None if prov else "설정 점검 탭에서 챗봇 API 키를 먼저 넣어 주세요."):
                with st.spinner("채점 기준에 따라 초안을 만드는 중…"):
                    try:
                        payload = [dict(i, model_answer=i["extra"].get("model", "")) for i in revs]
                        out = llm.feedback_draft(cfg, payload)
                        ss[f"draft_{key}"] = {d["act_id"]: {"score": d.get("score"), "comment": d.get("comment", "")} for d in out}
                        st.rerun()
                    except Exception as e:
                        st.error(f"초안을 만들지 못했습니다: {type(e).__name__}")
            if c2.button("채점과 피드백 저장", type="primary", key=f"save_{key}"):
                store.upsert_feedback([{"user_key": key, "act_id": r["act_id"], "score": "" if pd.isna(r["점수(0~3)"]) else int(r["점수(0~3)"]),
                                        "comment": r["피드백"] or "", "teacher": me.get("email") or me["user_key"]} for _, r in ed.iterrows()])
                ss.pop(f"draft_{key}", None)
                st.success("저장했습니다. 학생의 '내 학습 기록'에 표시됩니다.")
            st.caption("AI 초안은 참고용입니다. 내용을 확인하고 고친 뒤 저장하세요. 채점 기준: 3점 지표를 근거로 문제 상황과 연결해 해석하고 활용 방안 제시, 2점 근거나 연결이 부족, 1점 결과 나열, 0점 관련 없음.")

    with t2:
        chk = sorted([i for i in items.values() if i["type"] in ("개념 확인", "자기 평가", "해 보기")], key=lambda i: i["act_id"])
        if chk:
            st.dataframe(pd.DataFrame([{"유형": i["type"], "개념": i["title"], "문항": i["q"], "학생 답": i["a"],
                                        "정답": "" if i["ok"] is None else ("O" if i["ok"] else "X"), "시도": i["attempts"] or "",
                                        "첫 시도 정답": "O" if i["first_ok"] else ("" if i["type"] != "개념 확인" else "X"), "시각": i["t"]} for i in chk]),
                         hide_index=True, use_container_width=True)
        else:
            st.info("아직 기록이 없습니다.")

    with t3:
        qs = [i for i in items.values() if i["type"] in ("퀴즈", "Reflection")]
        if qs:
            st.dataframe(pd.DataFrame([{"유형": i["type"], "제목": i["title"], "문항": i["q"], "답/결과": i["a"],
                                        "정답": "" if i["ok"] is None else ("O" if i["ok"] else "X"), "시각": i["t"]} for i in qs]),
                         hide_index=True, use_container_width=True)
        else:
            st.info("아직 기록이 없습니다.")

    with t4:
        chats = [r for r in rs if r.get("type") == "챗봇 질문"]
        if chats:
            for r in chats[::-1][:50]:
                with st.expander(f"{r['timestamp']} · {r.get('title', '')} · {r['question'][:40]}"):
                    st.markdown(f"**질문** {r['question']}")
                    st.markdown(f"**답변** {r['answer']}")
        else:
            st.info("챗봇에 질문한 기록이 없습니다.")

    st.markdown("##### 종합 피드백")
    ov = fbs.get("_overall", {})
    with st.form(f"ov_{key}"):
        c1, c2 = st.columns([1, 4])
        score = c1.text_input("총점", value=str(ov.get("score", "")))
        comment = c2.text_area("학생에게 보일 종합 피드백", value=ov.get("comment", ""), height=90)
        if st.form_submit_button("종합 피드백 저장"):
            store.upsert_feedback([{"user_key": key, "act_id": "_overall", "score": score, "comment": comment,
                                    "teacher": me.get("email") or me["user_key"]}])
            st.success("저장했습니다.")


def teacher_page(store, cfg, me, render_learning, top_line, logout):
    top_line(f"<b>교사 · {me.get('name') or me.get('email')}</b> · 기록 저장: {'구글 시트' if store.kind == 'sheets' else '서버 임시 파일(로컬)'}")
    tab_rec, tab_app, tab_test, tab_cfg = st.tabs(["학생 기록 관리", "학습 앱 보기", "체험 계정", "설정 점검"])

    with tab_rec:
        c1, c2, c3 = st.columns([2, 1, 1])
        inc = c1.toggle("체험 계정 포함", value=True)
        if c2.button("새로고침"):
            store.flush(force=True)
            store._read("records", fresh=True)
            st.rerun()
        recs, users, fbs = store.records(), store.users(), store.feedback()
        df = build_summary(recs, users, fbs, inc)
        if df.empty:
            st.info("아직 학생 기록이 없습니다. 체험 계정으로 로그인해 문제를 풀어 보면 여기에 나타납니다.")
        else:
            c3.download_button("요약 CSV", df.drop(columns=["user_key"]).to_csv(index=False).encode("utf-8-sig"),
                               "학습기록_요약.csv", "text/csv")
            st.download_button("전체 활동 기록 CSV", pd.DataFrame(recs).to_csv(index=False).encode("utf-8-sig"),
                               "학습기록_전체.csv", "text/csv")
            st.caption("행을 누르면 아래에 그 학생의 자세한 기록과 채점 화면이 열립니다. 자기평가는 1(헷갈림)~3(설명 가능) 평균입니다.")
            ev = st.dataframe(df.drop(columns=["user_key"]), hide_index=True, use_container_width=True,
                              on_select="rerun", selection_mode="single-row", key="sumtable")
            sel = ev.selection.rows if ev and ev.selection else []
            if sel:
                row = df.iloc[sel[0]]
                student_detail(store, cfg, me, row["user_key"], f"{row['학번']} {row['이름']} {row['체험']}")

    with tab_app:
        opts = ["교사로 보기 (모든 페이지 열림, 기록 안 남김)"] + [f"{k} · {v['name']}로 체험" for k, v in TEST_ACCOUNTS.items()]
        pick = st.radio("보기 방식", opts, horizontal=True, label_visibility="collapsed")
        if pick == opts[0]:
            render_learning({"user_key": "master-view:" + me["user_key"], "student_id": "", "name": me.get("name", "교사"),
                             "is_test": True, "role": "teacher"}, True, key="learn_teacher")
        else:
            k = pick.split(" ")[0]
            t = TEST_ACCOUNTS[k]
            render_learning({"user_key": f"test:{k}", "student_id": t["student_id"], "name": t["name"], "is_test": True,
                             "role": "student"}, False, key=f"learn_{k}")

    with tab_test:
        st.markdown("체험 계정은 학생처럼 기록이 저장됩니다. 수업 전에 시연하고 나서 초기화하세요.")
        st.write(f"체험 PIN: `{cfg['test_pin']}`" + (" (기본값입니다. secrets에서 바꾸세요)" if str(cfg['test_pin']) == DEFAULT_TEST_PIN else ""))
        recs = store.records()
        for k, v in TEST_ACCOUNTS.items():
            n = sum(1 for r in recs if r["user_key"] == f"test:{k}")
            c1, c2, c3 = st.columns([2, 2, 1])
            c1.markdown(f"**{k}** · {v['student_id']} {v['name']}")
            c2.write(f"기록 {n}건")
            if c3.button("초기화", key=f"reset_{k}", disabled=n == 0):
                ss[f"confirm_{k}"] = True
            if ss.get(f"confirm_{k}"):
                st.warning(f"{k}의 기록과 피드백을 모두 지웁니다. 되돌릴 수 없습니다.")
                a, b = st.columns(2)
                if a.button("지우기", key=f"yes_{k}", type="primary"):
                    store.delete_user_data(f"test:{k}")
                    ss.pop(f"confirm_{k}")
                    for kk in ("lrn_items", "lrn_quizzes", "loaded_for"):
                        ss.pop(kk, None)
                    st.rerun()
                if b.button("취소", key=f"no_{k}"):
                    ss.pop(f"confirm_{k}")
                    st.rerun()

    with tab_cfg:
        sa, sid = sheets_cfg()
        prov, pname = llm.provider(cfg)
        def line(ok, title, detail):
            st.markdown(f"{'✅' if ok else '⚠️'} **{title}** · {detail}")
        line(store.kind == "sheets", "기록 저장소", f"[구글 시트 열기]({store.url})" if store.kind == "sheets" else
             ("시트 연결 실패: " + ss.get("_store_error", "") if sa else "secrets에 [sheets]와 [gcp_service_account]가 없어 로컬 파일에 저장 중"))
        line(google_login_ready(), "구글 로그인", "설정됨" if google_login_ready() else "secrets의 [auth] 항목이 비어 있음")
        line(bool(prov), "학습 챗봇", pname if prov else "ANTHROPIC_API_KEY 또는 GEMINI_API_KEY가 없음")
        line(str(cfg["master_password"]) != DEFAULT_MASTER_PASSWORD, "마스터 비밀번호",
             "변경됨" if str(cfg["master_password"]) != DEFAULT_MASTER_PASSWORD else "기본값 사용 중 · 배포 전 반드시 바꾸세요")
        line(bool(cfg["teacher_emails"]), "교사 구글 계정", ", ".join(cfg["teacher_emails"]) or "teacher_emails가 비어 있음")
        line(True, "허용 도메인", ", ".join(cfg["allowed_domains"]) or "제한 없음(모든 구글 계정)")
        st.caption("설정 방법은 README.md에 단계별로 정리되어 있습니다.")
