import os

import streamlit as st
from openai import OpenAI

from rates_util import invest_one, long_date, pct_changes

MODEL = "openai/gpt-oss-120b"


def groq_key():
    """GROQ_API_KEY from wherever this is running.

    st.secrets covers Streamlit Cloud and a local .streamlit/secrets.toml, but it
    does NOT fall back to environment variables - and reading it at all raises
    when no secrets file exists. The environment is where a Codespaces secret
    lands, which is also where summary.py looks for the same key.
    """
    try:
        key = st.secrets.get("GROQ_API_KEY")
        if key:
            return key
    except Exception:
        pass
    return os.environ.get("GROQ_API_KEY")


def _table_lines(changes, amount):
    return [
        f"{r['quote_code']}|{r['name']}|{r['pct_change']:+.2f}|"
        f"{r['first_rate']:.4f}|{r['last_rate']:.4f}|{invest_one(r, amount):.2f}"
        for _, r in changes.iterrows()
    ]


def build_chat_context(range_rates, base_code, amount=100, crypto_rates=None):
    """Everything the chatbot is allowed to know, as plain text for the prompt.

    Two sections, built the same way the Rankings/Insights and Crypto tabs
    compute their own numbers, so the chatbot can never say something that
    disagrees with what's on screen:
    - national currencies (range_rates), which by this point has already had
      any redenominated currency's meaningless percent change filtered out -
      the caller is expected to pass a frame with those rows already dropped,
      the same way every other tab does.
    - cryptocurrencies (crypto_rates), kept in their own section and never
      compared against the first group, for the same reason the Crypto tab
      never ranks them together: one group has years of history, the other
      days or weeks.
    """
    changes = pct_changes(range_rates, base_code)
    if changes.empty:
        sections = ["No national-currency exchange rate data is available for the selected dates."]
    else:
        start = long_date(range_rates["date"].min().date())
        end = long_date(range_rates["date"].max().date())
        sections = [
            f"National currencies. Base currency: {base_code}. Dates covered: {start} to {end}.\n"
            f"Columns: code|name|pct_change|units per 1 {base_code} on first day|"
            f"units per 1 {base_code} on last day|value on last day of {amount} {base_code} "
            f"converted on first day\n" + "\n".join(_table_lines(changes, amount))
        ]

    if crypto_rates is not None and not crypto_rates.empty:
        crypto_changes = pct_changes(crypto_rates, base_code, scope="crypto")
        if not crypto_changes.empty:
            c_start = long_date(crypto_rates["date"].min().date())
            c_end = long_date(crypto_rates["date"].max().date())
            sections.append(
                f"Cryptocurrencies, tracked separately from national currencies. Never "
                f"compare a pct_change between this section and the one above - one "
                f"group has years of history, the other days or weeks, so the same "
                f"percent change does not mean the same thing. Base currency: "
                f"{base_code}. Dates covered: {c_start} to {c_end}.\n"
                f"Columns: code|name|pct_change|units per 1 {base_code} on first day|"
                f"units per 1 {base_code} on last day|value on last day of {amount} {base_code} "
                f"converted on first day\n" + "\n".join(_table_lines(crypto_changes, amount))
            )

    return "\n\n".join(sections)


#creates the function for the chat box
def show_chat(data_context):
    st.subheader("Ask About Exchange Rates")
    #if the previous converstation was not archived then nothing is returned
    if "chat_messages" not in st.session_state:
        st.session_state.chat_messages = []
    #st.session_state.chat_messages recalls previous conversation
    for message in st.session_state.chat_messages:
        with st.chat_message(message["role"]):
            st.write(message["content"].replace("$", "\\$"))
    #holds a message prompt in the chatbox asking you to ask it a question 
    question = st.chat_input("Ask a question about exchange rates...")

    if not question:
        return

    st.session_state.chat_messages.append({
        "role": "user",
        "content": question
    })

    with st.chat_message("user"):
        st.write(question)

    api_key = groq_key()
    if not api_key:
        # name the actual problem instead of blaming the service: a missing key
        # used to fall into the same branch as a network failure
        answer = (
            "The chat needs a Groq API key. Set GROQ_API_KEY as an environment "
            "variable, or add it to .streamlit/secrets.toml."
        )
        st.session_state.chat_messages.append({"role": "assistant", "content": answer})
        with st.chat_message("assistant"):
            st.warning(answer)
        return

    try:
        client = OpenAI(
            base_url="https://api.groq.com/openai/v1",
            api_key=api_key,
            timeout=30
        )

        system_prompt = (
            "You are a helpful currency exchange assistant. "
            "Explain answers in simple language for beginners, in under 120 words. "
            "Use ONLY the table(s) below. Quote their numbers exactly and never invent rates, dates or "
            "calculations. There may be a national-currencies table and a separate cryptocurrencies "
            "table; never compare a pct_change from one table against a pct_change from the other. "
            "The tables cover the current base currency and date range only. "
            "pct_change is how much a currency gained or lost in value against the base currency. "
            "A positive value means the base buys fewer units of it, so travelling there costs more. "
            "A negative value means the base goes further there. "
            "To compare two countries, compare their pct_change values and say which lets the base go further. "
            "Exchange rates show conversion only, not local prices, so say that when comparing travel. "
            "For investment questions use the last column. It assumes the money was converted on the first day "
            "and back on the last day, with no interest or fees, and it is only given for the amount in the "
            "column heading. Do not work out other amounts. "
            "If a currency or date is not in the tables, say it is not in this dashboard's data. "
            "If asked whether to buy a currency or what rates will do next, say you cannot give advice or "
            "predict rates, then describe only what the table shows.\n\n"
            f"{data_context}"
        )
        #Allows the chatbox to archive the last 8 inquiries incase it needs to be recalled
        recent_messages = st.session_state.chat_messages[-8:]

        response = client.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                *recent_messages
            ]
        )

        answer = response.choices[0].message.content

        if not answer:
            raise ValueError("Empty response")

    except Exception as e:
        print("GROQ ERROR:", type(e).__name__, str(e))

        answer = (
            "Sorry, the chat is temporarily unavailable. "
            "Please try again later."
        )

    st.session_state.chat_messages.append({
        "role": "assistant",
        "content": answer
    })

    with st.chat_message("assistant"):
        st.write(answer.replace("$", "\\$"))