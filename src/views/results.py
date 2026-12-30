"""
views/results.py — drawing a MarkingReport (used by two screens).
==================================================================

The same feedback appears right after marking (views/mark.py) and when a
student reopens an old answer (views/history.py). Writing the drawing code
once, here, keeps both screens identical and means a design change only has
to be made in one place.

    marker.MarkingReport ─┐
                          ├─► render_report() ─► score card + 4 tabs
    sources dict ─────────┘   (sources_from_retrieval() builds that dict: the
                               ONE paper + question the answer was marked
                               against, found by marker.matched_chunk(). It is
                               saved with the answer by database.save_attempt())
"""

import altair as alt
import pandas as pd
import streamlit as st

from config import ASSESSMENT_OBJECTIVES
from marker import MarkingReport, matched_chunk
from retriever import RetrievalResult
from views.shared import score_verdict
from views.theme import GOLD, GREEN, chips, score_ring, section


def sources_from_retrieval(retrieval: RetrievalResult, report: MarkingReport) -> dict:
    """Record WHERE the question came from: the one mark-scheme question the
    answer was marked against (not every candidate the search looked at).
    Plain data, so database.py can store it as JSON."""
    chunk = matched_chunk(report, retrieval)
    if chunk is None:
        return {}
    d = chunk.document
    return {
        "syllabus": d.syllabus, "session": d.session, "year": d.year,
        "paper": d.paper, "question": chunk.question,
    }


def source_label(sources: dict) -> str:
    """'9609 · May/June 2026 · Paper 1 (variant 1) · Question 5(b)'."""
    if not sources.get("question"):
        return ""
    paper = sources.get("paper") or ""
    paper_text = f"Paper {paper[0]} (variant {paper[1:]})" if len(paper) > 1 else (f"Paper {paper}" if paper else "")
    parts = [sources.get("syllabus"), f"{sources.get('session') or ''} {sources.get('year') or ''}".strip(),
             paper_text, f"Question {sources['question']}"]
    return " · ".join(p for p in parts if p)


def render_report(report: MarkingReport, sources: dict) -> None:
    if not report.matched_question:
        st.warning("**This answer couldn't be marked against the available mark schemes.**\n\n"
                   + (report.not_matched_reason or "")
                   + "\n\nTry pasting the exact question, or choose the paper and question from the "
                     "exact-question menu.",
                   icon=":material/warning:")
        return

    # --- Score card (dark green, styled by .st-key-scorecard in theme.py) -----
    percent = report.marks_awarded / report.marks_available if report.marks_available else 0
    lost = report.marks_available - report.marks_awarded
    where_from = source_label(sources) or report.matched_source
    with st.container(key="scorecard"):
        ring, a, b = st.columns([1.1, 1, 3.2], gap="medium", vertical_alignment="center")
        with ring:
            st.html(score_ring(percent, "score"))
        a.metric("Your mark", f"{report.marks_awarded} / {report.marks_available}", f"{percent:.0%}",
                 delta_color="off")
        a.metric("Marks lost", lost)
        with b:
            st.markdown(score_verdict(percent), unsafe_allow_html=True)
            st.caption(where_from + (f" · {report.level_reached}" if report.level_reached else ""))
            st.markdown(f"**Question:** {report.question_text}")
            st.write(report.summary)
            # Where the lost marks went, skill by skill (e.g. "AO4 Evaluation: 5 of 6").
            gaps = [(fb, fb.marks_available - fb.marks_awarded) for fb in report.objective_feedback
                    if fb.marks_available > fb.marks_awarded]
            if gaps:
                st.markdown(f"**You lost {lost} mark{'s' if lost != 1 else ''}:** " + " · ".join(
                    f"{fb.objective} {ASSESSMENT_OBJECTIVES[fb.objective][0]} −{gap} (of {fb.marks_available})"
                    for fb, gap in sorted(gaps, key=lambda g: g[0].objective)))

    # --- Detail tabs ---------------------------------------------------------
    t1, t2, t3, t4 = st.tabs([":material/fact_check: Marks earned & lost", ":material/trending_up: How to improve",
                              ":material/psychology: Topics & skills (AO1–AO4)", ":material/source: Sources used"])

    with t1:
        # The strict check's reasons (marker._tidy → strict_marking.py): for every
        # skill that lost marks, which level was reached, which requirement of the
        # next level was missing, and why the mark sits where it does in the band.
        if report.deductions:
            with st.container(border=True, key="deductions"):
                section("Why marks were deducted", small=True)
                for line in report.deductions:
                    st.markdown(f":material/remove_circle: {line}")
                if report.strictly_checked:
                    st.caption("Checked strictly against this question's level descriptors: a level only counts "
                               "when every requirement is met, and the top mark of a band only when it is met securely.")
        earned = [p for p in report.mark_breakdown if p.awarded]
        missed = [p for p in report.mark_breakdown if not p.awarded]
        col_e, col_m = st.columns(2, gap="medium")
        with col_e:
            section(f"Marks you earned ({sum(p.marks for p in earned)})", small=True)
            for i, p in enumerate(earned):
                with st.container(key=f"earned_{i}"):
                    st.markdown(f":material/check_circle: **{p.assessment_objective} · {p.marks} "
                                f"mark{'s' if p.marks != 1 else ''}** — {p.point}")
                    st.caption(f"Where: “{p.evidence}”")
        with col_m:
            section(f"Marks you lost ({sum(p.marks for p in missed)})", small=True)
            for i, p in enumerate(missed):
                with st.container(key=f"missed_{i}"):
                    st.markdown(f":material/cancel: **{p.assessment_objective} · {p.marks} "
                                f"mark{'s' if p.marks != 1 else ''}** — {p.point}")
                    st.caption(f"What was missing: {p.evidence}")
            if not missed:
                st.success("You didn't miss any marks on this question.", icon=":material/celebration:")

    with t2:
        section("What to do next time", small=True)
        for i, tip in enumerate(report.areas_for_improvement, start=1):
            st.markdown(f"{i}. {tip}")
        if report.examiner_tips:
            section("What examiners say", small=True)
            for tip in report.examiner_tips:
                st.markdown(f"- {tip}")
        section("Suggested full-mark answer", small=True)
        with st.container(border=True):
            st.markdown(report.suggested_answer)
        with st.expander("Copy the suggested answer as plain text", icon=":material/content_copy:"):
            st.code(report.suggested_answer, language=None, wrap_lines=True)

    with t3:
        section("Topics to revise", small=True)
        if report.topics_to_study:
            st.html(chips(report.topics_to_study))
        else:
            st.markdown("_None: your knowledge was secure._")
        section("Your writing skills", small=True)
        assessed = [fb for fb in report.objective_feedback if fb.marks_available]
        if assessed:
            st.altair_chart(skills_chart(assessed), use_container_width=True)
        for fb in sorted(report.objective_feedback, key=lambda f: f.objective):
            name, description = ASSESSMENT_OBJECTIVES[fb.objective]
            with st.container(border=True):
                if fb.marks_available:
                    st.progress(min(fb.marks_awarded / fb.marks_available, 1.0),
                                text=f"**{fb.objective} {name}**: {fb.marks_awarded} / {fb.marks_available} marks")
                else:
                    st.markdown(f"**{fb.objective} {name}**: not assessed in this question")
                st.caption(description)
                st.write(fb.comment)
                if fb.marks_available and fb.marks_awarded < fb.marks_available:
                    st.markdown(f"**How to improve:** {fb.how_to_improve}")

    with t4:
        # Only the paper and question this answer was marked against.
        # (Answers saved before this change stored a list of every search
        # candidate; for those we fall back to the AI's own matched_source.)
        section("Where this question comes from", small=True)
        st.markdown(f":material/menu_book: **{where_from}**")
        st.caption("Your mark comes only from the official mark scheme for this question.")

    # --- Take the feedback away ----------------------------------------------
    st.download_button("Download this feedback", data=feedback_text(report, where_from),
                       file_name="feedback.md", mime="text/markdown", icon=":material/download:",
                       help="Saves the mark, breakdown, advice and suggested answer as a text file.")


def skills_chart(feedback) -> alt.Chart:
    """Earned vs available marks per AO, with a hover tooltip."""
    rows = []
    for fb in sorted(feedback, key=lambda f: f.objective):
        name = f"{fb.objective} {ASSESSMENT_OBJECTIVES[fb.objective][0]}"
        rows.append({"Skill": name, "Marks": fb.marks_awarded, "Kind": "Earned", "Of": fb.marks_available})
        rows.append({"Skill": name, "Marks": fb.marks_available - fb.marks_awarded, "Kind": "Missed",
                     "Of": fb.marks_available})
    data = pd.DataFrame(rows)
    return alt.Chart(data).mark_bar(cornerRadius=3, height=22).encode(
        y=alt.Y("Skill:N", title=None, sort=None),
        x=alt.X("sum(Marks):Q", title="Marks", axis=alt.Axis(tickMinStep=1, format="d")),
        color=alt.Color("Kind:N", scale=alt.Scale(domain=["Earned", "Missed"], range=[GREEN, GOLD]),
                        legend=alt.Legend(orient="top", title=None)),
        order=alt.Order("Kind:N"),
        tooltip=["Skill", "Kind", "Marks", alt.Tooltip("Of:Q", title="Available")],
    ).properties(height=40 * len(feedback) + 30)


def feedback_text(report: MarkingReport, where_from: str) -> str:
    """The same feedback as plain Markdown, for the download button."""
    lines = [f"# Feedback: {report.marks_awarded}/{report.marks_available}", "", f"*{where_from}*", "",
             f"**Question:** {report.question_text}", "", report.summary, "", "## Marks earned"]
    lines += [f"- {p.assessment_objective} · {p.marks}: {p.point} (\"{p.evidence}\")"
              for p in report.mark_breakdown if p.awarded] or ["- none"]
    if report.deductions:
        lines += ["", "## Why marks were deducted"] + [f"- {d}" for d in report.deductions]
    lines += ["", "## Marks lost"]
    lines += [f"- {p.assessment_objective} · {p.marks}: {p.point}: {p.evidence}"
              for p in report.mark_breakdown if not p.awarded] or ["- none"]
    lines += ["", "## What to do next time"] + [f"{i}. {t}" for i, t in enumerate(report.areas_for_improvement, 1)]
    if report.examiner_tips:
        lines += ["", "## What examiners say"] + [f"- {t}" for t in report.examiner_tips]
    lines += ["", "## Topics to revise"] + [f"- {t}" for t in report.topics_to_study]
    lines += ["", "## Suggested full-mark answer", "", report.suggested_answer, ""]
    return "\n".join(lines)
