"""
views/ — one file per screen of the app.

app.py (the router) decides which of these to show:

    Public (logged out)          Student (logged in)
    ───────────────────          ──────────────────────────────────────────
    landing.py   home page       dashboard.py  progress overview (home)
    account.py   log in/sign up  mark.py       the RAG + OKF marking flow
                                 history.py    every past result
                                 library.py    browse documents
                                 add_content.py  add/convert PDFs
                                 profile.py    name, default board/grade, password

shared.py and results.py hold code several screens reuse.
(The folder is called "views", not "pages", because Streamlit treats a folder
named "pages" specially and would add its own menu.)
"""
