"""
views/account.py — log in and create an account.
================================================

On success we store the student's id in st.session_state["user_id"]. app.py
checks that value on every re-run: if it is set, the student pages (dashboard,
marker, history…) appear; if not, only the public pages do. That one value is
what "being logged in" means in this app.

    form ─► auth.log_in() / auth.sign_up() ─► session_state.user_id ─► app.py shows the dashboard
"""

import streamlit as st

import auth
from db_connection import is_shared
from views.shared import active_boards, board_label, coming_soon_note
from views.theme import page_header

TABS = ["Log in", "Create account"]


def _logged_in(user) -> None:
    st.session_state.user_id = user.id
    st.rerun()  # app.py now builds the student navigation and opens the dashboard


def page() -> None:
    _, middle, _ = st.columns([1, 1.6, 1])
    with middle:
        page_header("Welcome", "Log in to see your progress, or create a free account to start.",
                    eyebrow="Business Marker")
        # The landing page's buttons set "account_choice" to open the right form.
        st.session_state.setdefault("account_choice", "Log in")
        choice = st.radio("Choose", TABS, horizontal=True, label_visibility="collapsed", key="account_choice")

        if choice == "Log in":
            with st.form("login", border=True):
                username = st.text_input("Username", autocomplete="username")
                password = st.text_input("Password", type="password", autocomplete="current-password")
                if st.form_submit_button("Log in", type="primary", width="stretch", icon=":material/login:"):
                    try:
                        _logged_in(auth.log_in(username, password))
                    except auth.AuthError as error:
                        st.error(str(error))
            st.caption("No account yet? Choose **Create account** above.")
        else:
            boards = active_boards()
            with st.form("signup", border=True):
                name = st.text_input("Your name")
                username = st.text_input("Choose a username", autocomplete="username",
                                         help="3–30 letters, numbers, dots, dashes or underscores.")
                password = st.text_input("Choose a password", type="password", autocomplete="new-password",
                                         help=f"At least {auth.MIN_PASSWORD_LENGTH} characters.")
                confirm = st.text_input("Confirm password", type="password", autocomplete="new-password")
                a, b = st.columns(2)
                board = a.selectbox("Exam board", boards, format_func=board_label,
                                    index=0 if len(boards) == 1 else None, placeholder="Choose (optional)",
                                    help=coming_soon_note() or None)
                grade = b.selectbox("Grade", [10, 11, 12, 13], index=None, format_func=lambda g: f"Grade {g}",
                                    placeholder="Choose (optional)")
                if st.form_submit_button("Create my account", type="primary", width="stretch",
                                         icon=":material/person_add:"):
                    try:
                        _logged_in(auth.sign_up(username, name, password, confirm, board, grade))
                    except auth.AuthError as error:
                        st.error(str(error))
            where = "in this app's online database" if is_shared() else "on this computer only"
            st.caption(f":material/lock: Your account and answers are saved {where}, so you can track your progress.")
