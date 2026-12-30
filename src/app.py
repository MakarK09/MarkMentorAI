"""
app.py — the entry point and ROUTER of the whole application.
=============================================================

THEORY (for beginners)
----------------------
This file uses STREAMLIT, a library that turns a Python script into a web app.
Streamlit RE-RUNS this whole script from top to bottom every time someone
clicks or types. On every run this file:

  1. sets up the page and the database (database.init_db),
  2. checks whether a student is logged in (st.session_state["user_id"]),
  3. builds the MENU (st.navigation) for that situation, and
  4. runs whichever page is selected.

That "decide which page to show" job is called ROUTING:

    logged OUT ─► Home (views/landing.py)   Log in / Sign up (views/account.py)
    logged IN  ─► HOME        Dashboard
                  ASSESSMENT  Mark an answer · My answers & feedback
                  RESOURCES   Content library · Add & manage content
                  ACCOUNT     My profile                          (views/*.py)

THE FULL PIPELINE BEHIND "Mark an answer"
-----------------------------------------
    config ─► knowledge_framework (OKF) ─► chunker ─► retriever (RAG search)
           ─► marker (Qwen/Claude) ─► database (saved) ─► dashboard / history

Run it from the project folder with:   .venv/bin/streamlit run src/app.py
"""

import os

import streamlit as st

import database
from db_connection import DatabaseUnavailable
from views import account, add_content, dashboard, friends, history, landing, library, mark, profile, vocabulary
from views.shared import PAGES, current_user
from views.theme import inject_css, logo, sidebar_user

# Must be the first Streamlit command. "wide" gives the dashboard room.
st.set_page_config(page_title="Business Answer Marker", page_icon=":material/workspace_premium:", layout="wide")
inject_css()  # the app's look: views/theme.py


def load_secrets() -> None:
    """Copy private settings from .streamlit/secrets.toml (in .gitignore, so it
    never goes to GitHub) into the environment, where the other files look:

      ANTHROPIC_API_KEY  only used when LLM_PROVIDER is "claude" (marker.py)
      DATABASE_URL       the shared online database (db_connection.py)

    A setting that is already in the environment wins.
    """
    for name in ("ANTHROPIC_API_KEY", "DATABASE_URL"):
        if os.environ.get(name):
            continue
        try:
            value = st.secrets.get(name, "")
        except Exception:  # no secrets file yet
            value = ""
        if value and "PASTE-YOUR" not in value:
            os.environ[name] = value


def show_unavailable(error: DatabaseUnavailable) -> None:
    """The online database can't be reached: say so and draw nothing else."""
    st.error(str(error), icon=":material/cloud_off:")
    st.stop()


load_secrets()


def log_out() -> None:
    """Forget everything about this browser session, then show the home page."""
    st.session_state.clear()
    st.rerun()


try:
    database.init_db()  # creates the tables the first time
    user = current_user()
except DatabaseUnavailable as problem:
    show_unavailable(problem)
if user is None and "user_id" in st.session_state:
    del st.session_state["user_id"]  # the account no longer exists

# st.Page wraps a function as a page; url_path is the address after the /.
if user is None:
    PAGES.update(
        home=st.Page(landing.page, title="Home", icon=":material/home:", url_path="home", default=True),
        account=st.Page(account.page, title="Log in / Sign up", icon=":material/login:", url_path="account"),
    )
    navigation = st.navigation([PAGES["home"], PAGES["account"]], position="top")
    logo(on_dark=False)  # top bar is white
else:
    PAGES.update(
        dashboard=st.Page(dashboard.page, title="Dashboard", icon=":material/space_dashboard:",
                          url_path="dashboard", default=True),
        mark=st.Page(mark.page, title="Mark an answer", icon=":material/rate_review:", url_path="mark"),
        history=st.Page(history.page, title="My answers & feedback", icon=":material/history_edu:",
                        url_path="history"),
        vocabulary=st.Page(vocabulary.page, title="Business vocabulary", icon=":material/style:",
                           url_path="vocabulary"),
        library=st.Page(library.page, title="Content library", icon=":material/local_library:", url_path="library"),
        add=st.Page(add_content.page, title="Add & manage content", icon=":material/cloud_upload:",
                    url_path="add-content"),
        profile=st.Page(profile.page, title="My profile", icon=":material/manage_accounts:", url_path="profile"),
        # The menu shows how many friend invites are waiting, e.g. "Friends (2)".
        friends=st.Page(friends.page, icon=":material/group:", url_path="friends",
                        title=f"Friends ({n})" if (n := len(database.incoming_requests(user.id))) else "Friends"),
    )
    # A dictionary groups the menu into labelled sections in the sidebar. The
    # same menu is used on every page; the current page is highlighted.
    navigation = st.navigation({
        "Home": [PAGES["dashboard"]],
        "Assessment": [PAGES["mark"], PAGES["history"]],
        "Learn": [PAGES["vocabulary"]],
        "Community": [PAGES["friends"]],
        "Resources": [PAGES["library"], PAGES["add"]],
        "Account": [PAGES["profile"]],
    })
    logo(on_dark=True)  # sidebar is dark green
    with st.sidebar:   # pinned to the bottom of the sidebar by theme.py
        sidebar_user(user.display_name, user.username)
        if st.button("Log out", icon=":material/logout:", width="stretch", help="Sign out of Business Marker"):
            log_out()

try:
    navigation.run()  # draw the selected page
except DatabaseUnavailable as problem:
    show_unavailable(problem)
