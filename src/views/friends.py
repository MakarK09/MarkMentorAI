"""
views/friends.py — FRIENDS: invite classmates and keep each other going.
=======================================================================

THEORY (for beginners)
----------------------
Studying with friends works because of gentle ACCOUNTABILITY: seeing a
friend's 6-day streak makes it easier to open the app today. But exam
answers and feedback are personal, so friends share only three numbers:

    • answers marked                  (how much practice)
    • average score of the last 5     (how it's going recently)
    • study streak                    (days in a row with any study)

Friendship is a two-step handshake (database.py, section 6): you invite a
student by USERNAME, and nothing is shared until they accept. Either of you
can remove the friendship at any time.

HOW THIS FILE CONNECTS TO THE REST OF THE APP
---------------------------------------------
    page()
      ├─ your_card()          what friends see about YOU   ─► database.friend_stats(you)
      ├─ invite_form()        invite by username           ─► database.send_friend_request()
      ├─ requests_section()   invites to accept / decline  ─► database.respond_to_request()
      │                       invites you sent (cancel)    ─► database.cancel_request()
      └─ friends_section()    each friend's three numbers  ─► database.friend_stats(friend)
                              (a leaderboard, by streak)   ─► database.remove_friend()
    app.py shows the number of waiting invites next to "Friends" in the menu
    (database.incoming_requests). The streak grows whenever views/mark.py,
    views/vocabulary.py save something (database.log_study_day).
"""

from html import escape

import streamlit as st

import database
from views.shared import current_user
from views.theme import card_head, empty_state, mini_bar, page_header, section, stat_card, status_pill, verdict_badge

STREAK_HELP = ("Days in a row with at least one study activity: marking an answer, practising flashcards or "
               "taking a vocabulary quiz. Studying today or yesterday keeps the streak alive.")


def streak_text(streak: database.Streak) -> str:
    if streak.current == 0:
        return "No streak yet"
    return f"{streak.current} day{'s' if streak.current != 1 else ''}"


def streak_pill(streak: database.Streak) -> str:
    """The streak, with words as well as colour (never colour alone)."""
    if streak.current == 0:
        return status_pill("No streak", "neutral")
    if streak.today:
        return status_pill(f"🔥 {streak.current}-day streak · studied today", "success")
    return status_pill(f"🔥 {streak.current}-day streak · study today to keep it", "warning")


def average_text(stats: database.FriendStats) -> str:
    if stats.recent_average is None:
        return "—"
    return f"{stats.recent_average:.0%}"


# ---------------------------------------------------------------------------
# 1. YOU: exactly what your friends can see
# ---------------------------------------------------------------------------
def your_card(user: database.User) -> None:
    stats = database.friend_stats(user.id)
    section("What your friends see", "Only these three numbers are shared. Your answers and feedback stay private.")
    c1, c2, c3 = st.columns(3)
    with c1:
        stat_card("task_alt", "Answers marked", str(stats.answers_marked), "All time")
    with c2:
        stat_card("monitoring", "Average of last 5", average_text(stats),
                  f"Based on {stats.recent_count} answer{'s' if stats.recent_count != 1 else ''}"
                  if stats.recent_count else "Appears after your first answer")
    with c3:
        stat_card("local_fire_department", "Study streak", streak_text(stats.streak),
                  ("Studied today" if stats.streak.today else "Study today to keep it going")
                  if stats.streak.current else f"Best: {stats.streak.best} days" if stats.streak.best
                  else "Study today to start one",
                  "up" if stats.streak.today else "")
    st.caption(STREAK_HELP + f" Your username is **@{user.username}**: share it so friends can invite you.")


# ---------------------------------------------------------------------------
# 2. INVITE BY USERNAME
# ---------------------------------------------------------------------------
def invite_form(user: database.User) -> None:
    with st.container(border=True):
        card_head("person_add", "Invite a friend", "Type their username exactly as it appears on their profile.")
        # st.form: typing doesn't re-run the page; the invite is sent on submit
        # (button or Enter), and clear_on_submit empties the box afterwards.
        with st.form("invite_form", clear_on_submit=True, border=False):
            a, b = st.columns([3, 1], vertical_alignment="bottom")
            username = a.text_input("Friend's username", placeholder="e.g. alex_k", key="invite_username",
                                    icon=":material/alternate_email:")
            sent = b.form_submit_button("Send invite", icon=":material/send:", type="primary", width="stretch")
        if sent:
            try:
                st.session_state.friends_notice = ("success", database.send_friend_request(user.id, username))
            except database.FriendError as error:
                st.session_state.friends_notice = ("error", str(error))
            st.rerun()   # redraw the lists below with the new invite


# ---------------------------------------------------------------------------
# 3. INVITES: to you (accept / decline) and from you (cancel)
# ---------------------------------------------------------------------------
def _respond(user_id: int, request_id: int, accept: bool, name: str) -> None:
    database.respond_to_request(user_id, request_id, accept)
    st.session_state.friends_notice = ("success", f"You and {name} are now friends!" if accept
                                       else f"Invite from {name} declined.")


def _cancel(user_id: int, request_id: int, name: str) -> None:
    database.cancel_request(user_id, request_id)
    st.session_state.friends_notice = ("info", f"Invite to {name} cancelled.")


def requests_section(user: database.User) -> None:
    incoming = database.incoming_requests(user.id)
    outgoing = database.outgoing_requests(user.id)
    if not incoming and not outgoing:
        return
    if incoming:
        section(f"Invites for you ({len(incoming)})", "Accept to share your three numbers with each other.", small=True)
        for link in incoming:
            with st.container(border=True):
                a, b, c = st.columns([4, 1.3, 1.3], vertical_alignment="center")
                a.markdown(f"**{link.user.display_name}** &nbsp; <small>@{escape(link.user.username)} · invited you "
                           f"on {link.since:%d %b %Y}</small>", unsafe_allow_html=True)
                b.button("Accept", icon=":material/check:", type="primary", width="stretch",
                         key=f"accept_{link.request_id}", on_click=_respond,
                         args=(user.id, link.request_id, True, link.user.display_name))
                c.button("Decline", icon=":material/close:", width="stretch", key=f"decline_{link.request_id}",
                         on_click=_respond, args=(user.id, link.request_id, False, link.user.display_name))
    if outgoing:
        section(f"Invites you sent ({len(outgoing)})", "Waiting for them to accept.", small=True)
        for link in outgoing:
            a, b = st.columns([5, 1.3], vertical_alignment="center")
            a.markdown(f"{status_pill('Waiting', 'warning')} &nbsp; **{escape(link.user.display_name)}** "
                       f"<small>@{escape(link.user.username)} · sent {link.since:%d %b %Y}</small>",
                       unsafe_allow_html=True)
            b.button("Cancel", icon=":material/undo:", width="stretch", key=f"cancel_{link.request_id}",
                     on_click=_cancel, args=(user.id, link.request_id, link.user.display_name))


# ---------------------------------------------------------------------------
# 4. YOUR FRIENDS: three numbers each, longest streak first
# ---------------------------------------------------------------------------
def _remove(user_id: int, friend_id: int, name: str) -> None:
    database.remove_friend(user_id, friend_id)
    st.session_state.friends_notice = ("info", f"{name} was removed from your friends.")


def friends_section(user: database.User) -> None:
    friends = database.list_friends(user.id)
    section(f"Your friends ({len(friends)})", "Sorted by study streak. Keep yours going!")
    if not friends:
        with st.container(border=True):
            empty_state("group", "No friends yet",
                        "Invite a classmate by their username above. Once they accept, you'll see each other's "
                        "answers marked, recent average and study streak here.")
        return
    rows = [(link, database.friend_stats(link.user.id)) for link in friends]
    rows.sort(key=lambda r: (r[1].streak.current, r[1].answers_marked), reverse=True)
    for rank, (link, stats) in enumerate(rows, start=1):
        with st.container(border=True):
            a, b, c, d, e = st.columns([3.2, 1.6, 2.2, 2.6, 0.9], vertical_alignment="center")
            a.markdown(f"**{rank}. {link.user.display_name}**  \n<small>@{escape(link.user.username)} · friends since "
                       f"{link.since:%d %b %Y}</small>", unsafe_allow_html=True)
            b.markdown(f"<small>Answers marked</small>  \n**{stats.answers_marked}**", unsafe_allow_html=True)
            if stats.recent_average is None:
                c.markdown("<small>Average of last 5</small>  \n**—**", unsafe_allow_html=True)
            else:
                c.markdown(f"<small>Average of last {stats.recent_count}</small>  \n**{average_text(stats)}** &nbsp;"
                           f"{verdict_badge(stats.recent_average)}" + mini_bar(stats.recent_average),
                           unsafe_allow_html=True)
            d.markdown(f"<small>Study streak</small>  \n{streak_pill(stats.streak)}", unsafe_allow_html=True)
            with e.popover("", icon=":material/more_vert:", help=f"Options for {link.user.display_name}"):
                st.markdown(f"Remove **{link.user.display_name}** from your friends? You'll stop seeing each "
                            "other's numbers.")
                st.button("Remove friend", icon=":material/person_remove:", key=f"remove_{link.user.id}",
                          on_click=_remove, args=(user.id, link.user.id, link.user.display_name))


def page() -> None:
    user = current_user()
    page_header("Friends", "Invite classmates by username and keep each other motivated. Friends see only how "
                "much you've practised, your recent average and your study streak.", eyebrow="Community")
    notice = st.session_state.pop("friends_notice", None)
    if notice:
        kind, text = notice
        {"success": st.success, "error": st.error}.get(kind, st.info)(text)
    your_card(user)
    invite_form(user)
    requests_section(user)
    friends_section(user)
