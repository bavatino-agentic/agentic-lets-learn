"""Knowledge upload and approval popup."""

import getpass

import requests
import streamlit as st

from src.frontend.components.ui import API_URL, issue_logger, show_api_error


def _load_pending_imports() -> None:
    try:
        response = requests.get(
            f"{API_URL}/datasets/imports",
            params={"status": "pending"},
            timeout=15,
        )
        response.raise_for_status()
        st.session_state.pending_dataset_imports = response.json()["imports"]
    except requests.RequestException as exc:
        issue_logger.error(
            "Dataset review queue request failed: %s", type(exc).__name__
        )
        st.session_state.pending_dataset_imports = []
        st.error("Unable to load the review queue.")


def _render_staging_form() -> None:
    default_category = st.session_state.get("latest_upload_category", "upload")
    upload_category = st.text_input(
        "Category",
        value=default_category,
        key="upload_category",
        help="Letters, digits, underscores, and hyphens only.",
    )
    uploaded_file = st.file_uploader(
        "Upload sources for the new knowledge",
        type=["png", "jpg", "jpeg", "pdf", "txt", "csv", "md"],
        key="dataset_upload_file",
    )
    with st.container(key="upload_primary_actions"):
        extract_clicked = st.button(
            "Extract",
            disabled=uploaded_file is None,
            use_container_width=True,
            key="stage_dataset_upload",
        )
        refresh_clicked = st.button(
            "Refresh",
            use_container_width=True,
            key="refresh_pending_reviews",
        )
    if refresh_clicked:
        _load_pending_imports()
    if extract_clicked:
        with st.spinner("Running extraction..."):
            try:
                response = requests.post(
                    f"{API_URL}/datasets/imports",
                    files={
                        "file": (
                            uploaded_file.name,
                            uploaded_file.getvalue(),
                            uploaded_file.type or "application/octet-stream",
                        )
                    },
                    data={"category": upload_category},
                    timeout=180,
                )
            except requests.RequestException as exc:
                issue_logger.error(
                    "Dataset upload request failed: %s", type(exc).__name__
                )
                st.error("Unable to reach the dataset import service.")
            else:
                if response.ok:
                    staged = response.json()
                    st.session_state.latest_upload_category = upload_category
                    st.success(
                        f"Staged {staged['record_key']} with "
                        f"{len(staged['changes'])} field change(s)."
                    )
                    _load_pending_imports()
                else:
                    show_api_error(response, "Dataset extraction failed.")


def _render_review_queue() -> None:
    pending_imports = st.session_state.get("pending_dataset_imports", [])
    if not pending_imports:
        st.caption("No pending integrations.")
        return

    selected = max(pending_imports, key=lambda item: item.get("created_at", ""))
    reviewer = getpass.getuser()
    extracted = selected["extracted"]
    with st.expander(
        "Extracted record",
        expanded=False,
        key=f"extracted_record_{selected['id']}",
    ):
        st.markdown(f"**Title:** {extracted.get('title', '')}")
        st.markdown(f"**Category:** {extracted.get('category', '')}")
        if extracted.get("effective_date"):
            st.markdown(f"**Effective date:** {extracted['effective_date']}")
        if extracted.get("summary"):
            st.markdown(f"**Summary:** {extracted['summary']}")
        for section in extracted.get("sections", []):
            st.markdown(f"**{section.get('heading', 'Section')}**")
            st.write(section.get("content", ""))
    st.caption(f"Reviewing as **{reviewer}**")
    review_reason = st.text_area(
        "Review note",
        key="dataset_review_reason",
        height=70,
    )
    with st.container(key="upload_review_actions"):
        approve = st.button(
            "Approve",
            type="primary",
            use_container_width=True,
        )
        reject = st.button("Reject", use_container_width=True)
    if not (approve or reject):
        return
    try:
        response = requests.post(
            f"{API_URL}/datasets/imports/{selected['id']}/review",
            json={
                "decision": "approve" if approve else "reject",
                "reviewer": reviewer,
                "reason": review_reason,
            },
            timeout=180,
        )
    except requests.RequestException as exc:
        issue_logger.error(
            "Dataset review request failed: %s", type(exc).__name__
        )
        st.error("Unable to submit the review.")
    else:
        if response.ok:
            result = response.json()
            st.session_state.upload_review_notice = {
                "type": "warning" if result.get("warning") else "success",
                "message": result.get("warning")
                or ("Record approved and indexed." if approve else "Record rejected."),
            }
            st.session_state.pending_dataset_imports = []
            st.session_state.chat_upload_results = []
            st.session_state.pop(f"extracted_record_{selected['id']}", None)
            st.session_state.pop("dataset_review_reason", None)
            st.rerun()
        else:
            show_api_error(response, "Unable to review this record.")


def render_upload_popup() -> None:
    with st.container(key="knowledge_upload_drawer"):
        st.markdown(
            '<div class="knowledge-upload-drawer-heading">'
            "<span>Upload Document</span>"
            "</div>",
            unsafe_allow_html=True,
        )
        if st.button(
            "",
            key="close_knowledge_upload_drawer",
            help="Close knowledge uploads",
            type="secondary",
        ):
            st.session_state.knowledge_upload_open = False
            st.rerun()
        st.markdown(
            '<div class="knowledge-upload-drawer-subtitle">'
            "Only approved records integrate into the data platform."
            "</div>",
            unsafe_allow_html=True,
        )
        notice = st.session_state.pop("upload_review_notice", None)
        if notice:
            if notice["type"] == "warning":
                st.warning(notice["message"])
            else:
                st.success(notice["message"])
        if "pending_dataset_imports" not in st.session_state:
            _load_pending_imports()
        for staged in st.session_state.get("chat_upload_results", []):
            if staged.get("error"):
                st.error(f"{staged['filename']}: {staged['error']}")
            else:
                st.success(
                    f"Staged {staged.get('record_key', staged.get('filename', 'record'))} "
                    f"with {len(staged.get('changes', []))} field change(s)."
                )
        _render_staging_form()
        _render_review_queue()


def render_upload_surfaces() -> None:
    if st.session_state.get("knowledge_upload_open", False):
        render_upload_popup()
    with st.container(key="open_upload_popup"):
        if st.button(
            "",
            key="open_upload_panel_action",
            help="Upload documents",
        ):
            st.session_state.knowledge_upload_open = not st.session_state.get(
                "knowledge_upload_open", False
            )
            st.rerun()
