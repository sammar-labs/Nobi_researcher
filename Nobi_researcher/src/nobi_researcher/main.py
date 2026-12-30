from pathlib import Path
import sys
from pathlib import Path

# Add the 'src' directory to sys.path so 'nobi_researcher' can be imported
SRC_DIR = Path(__file__).resolve().parents[1]
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from nobi_researcher.openrouter_engine import FreeRouter

import streamlit as st
 
from nobi_researcher.analyzer_agent import run_research_agent
from nobi_researcher.pdf_maker_agent import save_report_as_pdf

# Page setup
st.set_page_config(page_title="NOBI_RESEARCHER", page_icon="🔍", layout="wide")

# Session states initialize karna
if "models" not in st.session_state:
    st.session_state.models = []
if "router" not in st.session_state:
    st.session_state.router = None
if "messages" not in st.session_state:
    st.session_state.messages = []
if "tools_only" not in st.session_state:
    st.session_state.tools_only = True  # Default: sirf tool-capable models dikhayein

# --- LEFT SIDEBAR ---
with st.sidebar:
    st.title("🔍 NOBI_RESEARCHER")
    st.markdown("---")

    # Toggle — sirf tool-calling models ya sab models
    st.session_state.tools_only = st.toggle(
        "🛠️ Tool-capable models only",
        value=st.session_state.tools_only,
        help="ON: Sirf woh models dikhayein jo tool-calling support karte hain "
             "(research agent ke liye zaroori). OFF: Saare free models.",
    )

    if st.button("🔄 Check Free Models", use_container_width=True):
        with st.spinner("Models fetch ho rahe hain..."):
            try:
                # Router sirf ek dafa banayein, phir cache TTL khud handle karega
                if st.session_state.router is None:
                    st.session_state.router = FreeRouter()
                st.session_state.models = st.session_state.router.get_model_ids(
                    tools_only=st.session_state.tools_only
                )
                if st.session_state.tools_only:
                    st.toast(f"{len(st.session_state.models)} tool-capable models mile!", icon="🛠️")
                else:
                    st.toast(f"{len(st.session_state.models)} free models mile!", icon="✅")
            except Exception as e:
                st.error(f"Models fetch nahi ho sake: {e}")

    model_select = None
    if st.session_state.models:
        # Best tool-capable model ko default suggested index banao
        default_idx = 0
        if st.session_state.tools_only and st.session_state.router:
            best = st.session_state.router.get_best_tool_model()
            if best and best in st.session_state.models:
                default_idx = st.session_state.models.index(best)

        model_select = st.selectbox(
            "Select Model:",
            st.session_state.models,
            index=default_idx,
            key="model_selectbox",  # stable state across reruns
        )

        if st.session_state.tools_only:
            st.success(f"🛠️ Active (Tool-Capable): `{model_select}`")
        else:
            st.success(f"Active: `{model_select}`")
    else:
        st.info("Upar button daba kar free models load karein.")

    st.markdown("---")
    if st.button("🗑️ Clear Chat", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

# --- MAIN AREA ---
st.header("How can I help you research today?")

# Purane messages dikhayein (PDF button ke saath)
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

        # Assistant messages par PDF download button
        if message["role"] == "assistant" and message.get("pdf_path"):
            pdf_path = message["pdf_path"]
            if Path(pdf_path).exists():
                with open(pdf_path, "rb") as f:
                    st.download_button(
                        label="📄 Download Report as PDF",
                        data=f,
                        file_name=Path(pdf_path).name,
                        mime="application/pdf",
                        key=f"pdf_dl_{pdf_path}",  # unique key per report
                    )

if prompt := st.chat_input("Apna research topic ya sawal likhein..."):
    if not model_select:
        st.warning("⚠️ Pehle left sidebar se koi model select karein!")
    else:
        # User message display karein
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        # Assistant response (Agent scraping + cleaning)
        with st.chat_message("assistant"):
            with st.spinner(f"🔍 `{model_select}` data scrape aur clean kar raha hai..."):
                cleaned_report = run_research_agent(prompt, model_select)
            st.markdown(cleaned_report)

            # --- PDF GENERATION ---
            pdf_path = None
            # Agar agent fail ho gaya (❌ wala message) to PDF banane ki koshot na karein
            if not cleaned_report.lstrip().startswith("❌"):
                try:
                    with st.spinner("📄 PDF generate ho rahi hai..."):
                        pdf_path = save_report_as_pdf(cleaned_report, topic=prompt)
                    st.toast("PDF report taiyar hai!", icon="📄")
                except Exception as e:
                    st.warning(f"PDF generate nahi ho saki: {e}")

            # PDF download button (current response ke liye)
            if pdf_path:
                with open(pdf_path, "rb") as f:
                    st.download_button(
                        label="📄 Download Report as PDF",
                        data=f,
                        file_name=Path(pdf_path).name,
                        mime="application/pdf",
                        key=f"pdf_dl_new_{len(st.session_state.messages)}",
                    )

        st.session_state.messages.append(
            {"role": "assistant", "content": cleaned_report, "pdf_path": pdf_path}
        )
