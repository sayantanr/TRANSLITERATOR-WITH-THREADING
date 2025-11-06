# streamlit_transliterator.py
# Streamlit app to transliterate many text files into multiple Indic scripts/schemes.
# Uses indic_transliteration (sanscript) — NOT aksharmukha.
# Install: pip install streamlit indic-transliteration

import streamlit as st
from indic_transliteration import sanscript
from indic_transliteration.sanscript import transliterate
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import tempfile
import zipfile
import os
from io import BytesIO
from typing import List, Tuple

st.set_page_config(page_title="Bulk Transliterator", layout="wide")

TARGETS = {
    "DEVANAGARI": sanscript.DEVANAGARI,
    "BENGALI": sanscript.BENGALI,
    "GUJARATI": sanscript.GUJARATI,
    "ORIYA": sanscript.ORIYA if hasattr(sanscript, 'ORIYA') else getattr(sanscript, 'ODIA'),
    "TAMIL": sanscript.TAMIL,
    "TELUGU": sanscript.TELUGU,
    "KANNADA": sanscript.KANNADA,
    "MALAYALAM": sanscript.MALAYALAM,
    "IAST": sanscript.IAST,
    "ITRANS": sanscript.ITRANS,
    "SLP1": sanscript.SLP1,
    "VELTHUIS": sanscript.VELTHUIS,
}

@st.cache_data
def available_targets():
    return list(TARGETS.keys())

st.title("Bulk Transliterator — fast multi-file, multi-script")
st.write("Upload many text files (example ~600 files, ~300MB). The app transliterates them into multiple target scripts/schemes.")

col1, col2 = st.columns([2,1])
with col1:
    uploaded_files = st.file_uploader("Upload .txt files (multiple)", type=["txt"], accept_multiple_files=True)
    source_scheme = st.selectbox("Source encoding/scheme (choose the scheme your files use)",
                                 options=["ITRANS", "SLP1", "IAST", "VELTHUIS", "HK", "DEVANAGARI", "BENGALI"], index=1)
    targets = st.multiselect("Target scripts/schemes (outputs)", options=available_targets(), default=available_targets())
    use_copy = st.checkbox("Keep original files (copy) instead of move/write over", value=True)

with col2:
    max_workers = st.slider("Parallel workers (threads)", min_value=2, max_value=32, value=min(8, (os.cpu_count() or 8)), step=1)
    show_preview = st.checkbox("Show preview of first file result", value=True)
    run_button = st.button("Start transliteration")

# Utility functions

def decode_bytes(b: bytes) -> str:
    """Try common decodings and fallback to latin-1."""
    for enc in ("utf-8", "utf-8-sig", "utf-16", "latin-1"):
        try:
            return b.decode(enc)
        except Exception:
            continue
    return b.decode("latin-1", errors="ignore")


def transliterate_text(text: str, src_scheme: str, tgt_scheme_constant) -> str:
    try:
        # transliterate handles the conversion; using provided scheme constants
        return transliterate(text, getattr(sanscript, src_scheme) if hasattr(sanscript, src_scheme) else src_scheme, tgt_scheme_constant)
    except Exception as e:
        # fallback: try lower-case names
        try:
            return transliterate(text, src_scheme.lower(), tgt_scheme_constant)
        except Exception:
            raise


def process_single(file_tuple: Tuple[Path, bytes], src_scheme: str, tgt_key: str) -> Tuple[str, str, bytes]:
    """Transliterate one file into one target. Returns (orig_name, out_relpath, bytes_content)."""
    orig_name, b = file_tuple
    text = decode_bytes(b)
    tgt_constant = TARGETS[tgt_key]
    out_text = transliterate(text, getattr(sanscript, src_scheme) if hasattr(sanscript, src_scheme) else src_scheme, tgt_constant)
    out_filename = f"{Path(orig_name).stem}_{tgt_key}{Path(orig_name).suffix}"
    return orig_name, out_filename, out_text.encode("utf-8")


def make_zip(results: List[Tuple[str,str,bytes]]) -> BytesIO:
    bio = BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for orig, outfn, data in results:
            # place files under folders named after target (outfn contains key)
            # outfn pattern: stem_TARGET.txt -> extract TARGET
            if "_" in outfn:
                try:
                    parts = outfn.split("_")
                    target = parts[-1].split(Path(outfn).suffix)[0]
                except Exception:
                    target = "out"
            else:
                target = "out"
            zf.writestr(f"{target}/{outfn}", data)
    bio.seek(0)
    return bio

# Main action
if run_button:
    if not uploaded_files:
        st.error("Please upload one or more .txt files first.")
    else:
        # Read files into memory list of tuples (filename, bytes)
        filelist = [(f.name, f.read()) for f in uploaded_files]
        total_files = len(filelist)
        st.info(f"Got {total_files} files — will produce {len(targets)} target sets ({total_files * len(targets)} output files).")

        progress_bar = st.progress(0)
        status_text = st.empty()

        results = []
        tasks = []
        # Build tasks list: (orig_name, bytes, target_key)
        job_list = []
        for name, b in filelist:
            for t in targets:
                job_list.append((name, b, t))

        total_jobs = len(job_list)
        completed = 0

        # Use ThreadPoolExecutor to avoid multiprocessing spawn issues on Windows in Streamlit
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            future_to_job = {ex.submit(lambda n,b,t: process_single((n,b), source_scheme, t), name, b, t): (name, t) for (name,b,t) in job_list}
            for fut in as_completed(future_to_job):
                name, t = future_to_job[fut]
                try:
                    orig, outfn, data = fut.result()
                    results.append((orig, outfn, data))
                except Exception as e:
                    st.warning(f"Failed: {name} -> {t} : {e}")
                completed += 1
                if total_jobs:
                    progress_bar.progress(int(completed * 100 / total_jobs))
                status_text.text(f"Processed {completed} / {total_jobs} files")

        # Create ZIP
        st.info("Packaging outputs into ZIP...")
        bio = make_zip(results)
        st.success("Done — download below")
        st.download_button("Download all outputs (zip)", data=bio, file_name="transliterated_outputs.zip", mime="application/zip")

        if show_preview and results:
            st.subheader("Preview — first file, first target")
            orig, outfn, data = results[0]
            st.write(f"Original: {orig} — Output filename: {outfn}")
            try:
                st.code(data.decode('utf-8')[:2000])
            except Exception:
                st.write("(binary data)" )


st.markdown("---")
st.caption("Notes:\n• This app uses indic_transliteration (sanscript) and explicitly **does not** use aksharmukha.\n• Streamlit file uploader may have server-side size limits; for very large batches consider running locally (`streamlit run streamlit_transliterator.py`).\n• For even higher throughput, run this script headless and increase `max_workers` or use a machine with more CPU cores.")
