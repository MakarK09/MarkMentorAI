"""
views/profile.py — the student's settings.
==========================================

The default exam board and grade saved here pre-fill the marking form
(views/mark.py) and the Library, so students don't pick them every time.
Saving calls database.update_profile(); the password form calls
auth.change_password(), which checks the current password first.
"""

import streamlit as st

import auth
import database
from views.shared import active_boards, board_label, coming_soon_note, current_user, get_catalogue
from views.theme import card_head, page_header


def page() -> None:
    user = current_user()
    catalogue = get_catalogue()
    page_header("My profile", "Your details, your usual exam board and grade, and your password.",
                eyebrow="Account")

    left, right = st.columns(2, gap="large")
    with left, st.form("profile"):
        card_head("badge", "Your details", "Your board and grade pre-fill the marking form and the library.")
        name = st.text_input("Your name *", value=user.display_name)
        boards = active_boards()
        board = st.selectbox("Usual exam board", boards, format_func=board_label,
                             index=boards.index(user.board) if user.board in boards else None,
                             placeholder="Choose your exam board", help=coming_soon_note() or None)
        # Every grade folder that exists for any board (10–13 if there are none yet).
        grades = sorted({g for b in boards for g in catalogue.grades(b)}) or [10, 11, 12, 13]
        grade = st.selectbox("Current grade", grades, format_func=lambda g: f"Grade {g}",
                             index=grades.index(user.grade) if user.grade in grades else None,
                             placeholder="Choose your grade")
        st.caption(f"Username: **{user.username}** (this can't be changed)")
        if st.form_submit_button("Save changes", type="primary", icon=":material/save:"):
            if not name.strip():
                st.error("Please enter your name.")
            else:
                database.update_profile(user.id, name.strip(), board, grade)
                # Also update the marking form's pre-selection for this session.
                st.session_state.board, st.session_state.grade = board, grade
                st.success("Saved.")
                st.toast("Profile saved", icon=":material/check_circle:")

    with right, st.form("password", clear_on_submit=True):
        card_head("lock", "Change password", "You'll need your current password.")
        current = st.text_input("Current password *", type="password", autocomplete="current-password")
        new = st.text_input("New password *", type="password", autocomplete="new-password",
                            help=f"At least {auth.MIN_PASSWORD_LENGTH} characters.")
        confirm = st.text_input("Confirm new password *", type="password", autocomplete="new-password")
        if st.form_submit_button("Change password", icon=":material/key:"):
            try:
                auth.change_password(user, current, new, confirm)
                st.success("Password changed.")
                st.toast("Password changed", icon=":material/key:")
            except auth.AuthError as error:
                st.error(str(error))
