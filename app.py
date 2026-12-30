"""The web page. Run locally with:  streamlit run app.py"""
import datetime
import os
import threading

import streamlit as st

import bot
import build_db

DAILY_LIMIT = int(os.environ.get("DAILY_LIMIT", "50"))  # questions per day for the whole site
SESSION_LIMIT = 25                                         # questions per visitor session
MAX_QUESTION = 500                                         # characters, because long questions cost more

EXAMPLES = [
    "How many objects are on view in the Egyptian Art department?",
    "Which Van Gogh paintings are on view, and in which galleries?",
    "What are the five most common object types?",
    "How many objects did the museum acquire in each decade of the 1900s?",
]

st.set_page_config(page_title="Collections chat", page_icon="🏛️")


@st.cache_resource
def prepare_database():
    if not os.path.exists(bot.DB_PATH):
        build_db.download_and_build(bot.DB_PATH)
    return True


@st.cache_resource
def daily_counter():
    """Shared by every visitor: today's date and how many questions were asked."""
    return {"date": datetime.date.today(), "count": 0, "lock": threading.Lock()}


def allowed_to_ask():
    counter = daily_counter()
    with counter["lock"]:
        if counter["date"] != datetime.date.today():
            counter["date"], counter["count"] = datetime.date.today(), 0
        if counter["count"] >= DAILY_LIMIT:
            return False, "The demo has reached today's question limit. Please try again tomorrow."
        if st.session_state.get("asked", 0) >= SESSION_LIMIT:
            return False, "You've reached the question limit for this session."
        counter["count"] += 1
    st.session_state["asked"] = st.session_state.get("asked", 0) + 1
    return True, None


st.title("Collections chat")
st.write("Ask a question about 500,000 objects from The Met's open-access collection data. "
         "The bot writes a database query, runs it, and answers. The query is shown so you can check it.")

with st.spinner("Preparing the database (first start only, about a minute)..."):
    prepare_database()

st.caption("Try one:")
cols = st.columns(2)
for i, example in enumerate(EXAMPLES):
    if cols[i % 2].button(example, use_container_width=True):
        st.session_state["question"] = example

question = st.text_input("Your question", key="question", max_chars=MAX_QUESTION)

if question and not os.environ.get("ANTHROPIC_API_KEY"):
    st.error("No model API key is set, so the bot can't answer yet. Set ANTHROPIC_API_KEY.")
elif question:
    ok, message = allowed_to_ask()
    if not ok:
        st.warning(message)
    else:
        with st.spinner("Thinking..."):
            result = bot.ask(question)
        if result["error"]:
            st.error(result["error"])
        else:
            st.markdown(f"**{result['answer']}**")
        if result["sql"] and result["sql"] != bot.CANNOT_ANSWER:
            with st.expander("The SQL query", expanded=bool(result["error"])):
                st.code(result["sql"], language="sql")
        if result["rows"]:
            with st.expander(f"The rows ({len(result['rows'])}{'+' if result['truncated'] else ''})"):
                st.dataframe([dict(zip(result["columns"], r)) for r in result["rows"]])

st.divider()
st.caption("Data: The Metropolitan Museum of Art Open Access dataset (CC0), modified: columns trimmed and "
           "renamed for this demo. This is an independent project, not affiliated with or endorsed by The Met. "
           "Answers are written by an AI model and can be wrong: check the query.")
