"""데이터 과학 학습 앱 (Streamlit)

학습 화면(개념, 시뮬레이터, 오렌지3 실습)은 components/learning/index.html 이 그리고,
이 파일은 로그인, 학습 기록 저장(구글 시트), 학습 챗봇, 교사 관리 화면을 맡습니다.
실행: streamlit run app.py
"""
from __future__ import annotations

import json
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from lib import llm
from lib.config import (DEFAULT_MASTER_PASSWORD, DEFAULT_TEST_PIN, TEST_ACCOUNTS, app_cfg, google_login_ready,
                        sheets_cfg)
from lib.store import LocalStore, SheetStore, as_bool, latest_items, now

ROOT = Path(__file__).parent
st.set_page_config(page_title="데이터 과학 학습 앱", page_icon="📈", layout="wide", initial_sidebar_state="collapsed")

learning = components.declare_component("learning", path=str(ROOT / "components" / "learning"))

st.markdown("""
<style>
header[data-testid="stHeader"], footer, #MainMenu, [data-testid="stToolbar"], [data-testid="stDecoration"] {display:none !important;}
.block-container {padding-top: 0.6rem !important; padding-bottom: 0 !important; max-width: 100% !important;}
iframe[title="learning"], iframe[title="app.learning"], div[data-testid="stCustomComponentV1"] iframe,
iframe[data-testid="stCustomComponentV1"] {height: calc(100vh - 64px) !important; min-height: 640px;}
.topline {display:flex; align-items:center; gap:10px; font-size:14px; color:#566174;}
</style>""", unsafe_allow_html=True)

CFG = app_cfg()
ss = st.session_state


@st.cache_resource(show_spinner="기록 저장소에 연결하는 중…")
def get_store():
    sa, sid = sheets_cfg()
    if sa:
        try:
            return SheetStore(sa, sid)
        except Exception as e:  # 시트 공유가 안 되었거나 키가 틀린 경우
            st.session_state["_store_error"] = f"{type(e).__name__}: {e}"
    return LocalStore(ROOT / "data" / "store.json")


store = get_store()


# ===================== 로그인 =====================
def set_identity(user_key, role, email="", student_id="", name="", is_test=False):
    ss.ident = dict(user_key=user_key, role=role, email=email, student_id=student_id, name=name, is_test=is_test)
    for k in ("lrn_items", "lrn_quizzes", "acked", "chat", "loaded_for"):
        ss.pop(k, None)


def logout():
    google = ss.get("ident", {}).get("via") == "google"
    for k in list(ss.keys()):
        del ss[k]
    if google:
        st.logout()
    st.rerun()


def login_page():
    st.markdown("## 데이터 과학 학습 앱")
    st.caption("회귀 · 군집 · 연관 분석을 개념, 시뮬레이터, 오렌지3 실습으로 배우고 학습 기록을 남깁니다.")
    c1, c2 = st.columns([1.2, 1])
    with c1:
        with st.container(border=True):
            st.markdown("#### 학교 구글 계정으로 로그인")
            if google_login_ready():
                doms = ", ".join("@" + d for d in CFG["allowed_domains"]) or "모든 구글 계정"
                st.write(f"학생과 선생님 모두 이 버튼으로 로그인합니다. (허용: {doms})")
                if st.button("구글 계정으로 로그인", type="primary", use_container_width=True):
                    st.login()
            else:
                st.info("구글 로그인이 아직 설정되지 않았습니다. 선생님이 secrets에 [auth] 항목을 넣으면 이 버튼이 나타납니다. "
                        "지금은 아래 체험용 계정이나 마스터 교사 계정으로 들어갈 수 있습니다.")
        if CFG["test_accounts"]:
            with st.container(border=True):
                st.markdown("#### 체험용 학생 계정")
                st.caption("학생처럼 앱을 체험해 보는 계정입니다. 기록은 '체험' 표시가 붙어 저장되고 교사 화면에서 초기화할 수 있습니다.")
                with st.form("test_login"):
                    acc = st.selectbox("계정", list(TEST_ACCOUNTS), format_func=lambda k: f"{k} · {TEST_ACCOUNTS[k]['name']}")
                    pin = st.text_input("체험 PIN", type="password")
                    if st.form_submit_button("체험 계정으로 시작"):
                        if pin == str(CFG["test_pin"]):
                            t = TEST_ACCOUNTS[acc]
                            set_identity(f"test:{acc}", "student", "", t["student_id"], t["name"], True)
                            ss.ident["via"] = "test"
                            st.rerun()
                        else:
                            st.error("PIN이 맞지 않습니다.")
    with c2:
        with st.container(border=True):
            st.markdown("#### 마스터 교사 로그인")
            st.caption("구글 로그인 설정과 관계없이 교사 권한으로 들어갑니다. 학생 기록 관리, 체험 계정 초기화, 설정 점검을 할 수 있습니다.")
            with st.form("master_login"):
                pw = st.text_input("마스터 비밀번호", type="password")
                if st.form_submit_button("교사로 로그인", type="primary"):
                    if pw == str(CFG["master_password"]):
                        set_identity("master", "teacher", "", "", "마스터 교사")
                        ss.ident["via"] = "master"
                        st.rerun()
                    else:
                        st.error("비밀번호가 맞지 않습니다.")


def resolve_identity() -> bool:
    if ss.get("ident"):
        return True
    if google_login_ready() and getattr(st.user, "is_logged_in", False):
        email = str(st.user.get("email") or "").lower()
        dom = email.split("@")[-1]
        is_teacher = email in CFG["teacher_emails"]
        if CFG["allowed_domains"] and dom not in CFG["allowed_domains"] and not is_teacher:
            st.error(f"{email} 계정은 이 앱을 쓸 수 없습니다. 학교 계정(@{', @'.join(CFG['allowed_domains'])})으로 로그인해 주세요.")
            if st.button("다른 계정으로 로그인"):
                st.logout()
            st.stop()
        u = next((x for x in store.users() if x.get("user_key") == email), {})
        set_identity(email, "teacher" if is_teacher else "student", email, u.get("student_id", ""),
                     u.get("name", "") or str(st.user.get("name") or ""), False)
        ss.ident["via"] = "google"
        return True
    return False


def ensure_profile():
    """구글 계정 학생은 처음 한 번 학번과 이름을 입력합니다."""
    me = ss.ident
    if me["role"] == "teacher" or me["is_test"] or me.get("student_id"):
        return True
    st.markdown("### 처음 오셨네요")
    st.write("선생님이 기록을 확인할 수 있도록 학번과 이름을 입력해 주세요. 한 번만 입력하면 됩니다.")
    with st.form("profile"):
        sid = st.text_input("학번 (예: 30215)")
        name = st.text_input("이름", value=me.get("name", ""))
        if st.form_submit_button("저장하고 시작", type="primary"):
            if not sid.strip() or not name.strip():
                st.error("학번과 이름을 모두 입력해 주세요.")
            else:
                me["student_id"], me["name"] = sid.strip(), name.strip()
                store.upsert_user(dict(user_key=me["user_key"], email=me["email"], student_id=me["student_id"],
                                       name=me["name"], is_test=False, role="student", first_seen=now(), last_seen=now()))
                st.rerun()
    return False


def touch_user(who: dict):
    if ss.get("_touched") == who["user_key"]:
        return
    ss["_touched"] = who["user_key"]
    try:
        prev = next((u for u in store.users() if u.get("user_key") == who["user_key"]), None)
        store.upsert_user(dict(user_key=who["user_key"], email=who.get("email", ""), student_id=who.get("student_id", ""),
                               name=who.get("name", ""), is_test=who.get("is_test", False), role=who.get("role", "student"),
                               first_seen=(prev or {}).get("first_seen") or now(), last_seen=now()))
    except Exception:
        pass


# ===================== 학습 화면 + 기록 처리 =====================
def load_learner(who: dict):
    if ss.get("loaded_for") == who["user_key"]:
        return
    rows = store.records(who["user_key"])
    ss.lrn_items = latest_items(rows)
    ss.lrn_quizzes = [v for v in ss.lrn_items.values() if v["type"] == "퀴즈"]
    ss.acked, ss.chat = [], {}
    ss.loaded_for = who["user_key"]


def rec_row(who: dict, e: dict, **over) -> dict:
    extra = dict(e.get("extra") or {})
    if e.get("level") is not None:
        extra["level"] = e["level"]
    row = dict(timestamp=now(), user_key=who["user_key"], student_id=who.get("student_id", ""), name=who.get("name", ""),
               is_test=bool(who.get("is_test")), act_id=e.get("act_id", ""), type=e.get("type", ""), page=e.get("page", ""),
               title=e.get("title", ""), question=str(e.get("q", ""))[:2000], answer=str(e.get("a", ""))[:4000],
               correct="" if e.get("ok") is None else bool(e.get("ok")), attempts=e.get("attempts", ""),
               first_ok="" if e.get("first_ok") is None else bool(e.get("first_ok")),
               extra=json.dumps(extra, ensure_ascii=False) if extra else "", uid=e.get("uid", ""))
    row.update(over)
    return row


def handle_events(ret, who: dict):
    if not isinstance(ret, dict):
        return
    seen = set(ss.get("acked", []))
    new = [e for e in (ret.get("events") or []) if isinstance(e, dict) and e.get("uid") and e["uid"] not in seen]
    if not new:
        return
    rows = []
    for e in new:
        if e.get("kind") == "rec":
            rows.append(rec_row(who, e))
            item = {k: e.get(k) for k in ("act_id", "type", "page", "title", "q", "a", "ok", "attempts", "first_ok", "level", "extra", "t")}
            ss.lrn_items[e["act_id"]] = item
            if e.get("type") == "퀴즈":
                ss.lrn_quizzes = (ss.lrn_quizzes + [item])[-30:]
        elif e.get("kind") == "chat":
            turns = e.get("messages") or []
            q = turns[-1]["content"] if turns else ""
            ans = llm.tutor_answer(CFG, turns, e.get("title", ""), e.get("context", ""))
            ss.chat[e["uid"]] = ans
            rows.append(rec_row(who, {"act_id": "chat", "type": "챗봇 질문", "page": e.get("page", ""), "title": e.get("title", ""),
                                      "q": q, "a": ans, "uid": e["uid"]}))
        ss.acked = (ss.get("acked", []) + [e["uid"]])[-300:]
    try:
        if not who["user_key"].startswith("master-view:"):  # 교사 미리보기는 기록하지 않음
            store.append_records(rows)
    except Exception as ex:
        st.toast(f"기록 저장이 잠시 지연되고 있습니다. ({type(ex).__name__})")
    st.rerun()


def render_learning(who: dict, teacher_mode: bool, key: str):
    load_learner(who)
    fb = {f["act_id"]: {"score": f.get("score", ""), "comment": f.get("comment", "")} for f in store.feedback(who["user_key"])}
    prov, pname = llm.provider(CFG)
    chat_recent = dict(list(ss.get("chat", {}).items())[-6:])
    ret = learning(
        user_key=who["user_key"], teacher=teacher_mode,
        profile={"student_id": who.get("student_id", ""), "name": who.get("name", ""), "is_test": bool(who.get("is_test"))},
        items=ss.lrn_items, quizzes=ss.lrn_quizzes[-30:], feedback=fb, acked=ss.get("acked", [])[-300:],
        chat=chat_recent, chat_ok=bool(prov), chat_name=pname, key=key, default=None)
    handle_events(ret, who)


def top_line(text: str):
    c1, c2 = st.columns([6, 1])
    c1.markdown(f"<div class='topline'>{text}</div>", unsafe_allow_html=True)
    if c2.button("로그아웃", use_container_width=True):
        logout()


# ===================== 메인 =====================
if not resolve_identity():
    login_page()
    st.stop()

me = ss.ident
if "_store_error" in ss and me["role"] == "teacher":
    st.warning("구글 시트에 연결하지 못해 이 서버의 임시 파일에 저장하고 있습니다. '설정 점검' 탭을 확인하세요.")
if not ensure_profile():
    st.stop()
touch_user(me)

if me["role"] == "teacher":
    from lib.teacher import teacher_page

    teacher_page(store, CFG, me, render_learning, top_line, logout)
else:
    label = f"{me.get('student_id', '')} {me.get('name', '')}" + (" · 체험 계정" if me.get("is_test") else "")
    top_line(f"<b>{label}</b> · 학습 기록이 선생님께 전달됩니다")
    render_learning(me, False, key="learn_student")
