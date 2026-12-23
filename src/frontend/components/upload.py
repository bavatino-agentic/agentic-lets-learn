"""Knowledge upload and approval popup."""

import getpass

import requests
import streamlit as st

from src.frontend.components.ui import API_URL, issue_logger, show_api_error


@st.cache_data(ttl=15, show_spinner=False)
def _load_existing_categories() -> list[str]:
    try:
        response = requests.get(
            f"{API_URL}/categories",
            params={"scope": "upload"},
            timeout=2,
        )
        response.raise_for_status()
        raw_categories = response.json().get("categories", [])
    except (requests.RequestException, ValueError, AttributeError):
        return []
    seen: set[str] = set()
    categories: list[str] = []
    for item in raw_categories:
        if isinstance(item, str):
            cleaned = item.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                categories.append(cleaned)
    return categories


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


def _submit_review(import_id: str, decision: str, reviewer: str) -> None:
    review_reason = st.session_state.get("dataset_review_reason", "")
    try:
        response = requests.post(
            f"{API_URL}/datasets/imports/{import_id}/review",
            json={
                "decision": decision,
                "reviewer": reviewer,
                "reason": review_reason,
            },
            timeout=180,
        )
    except requests.RequestException as exc:
        issue_logger.error(
            "Dataset review request failed: %s", type(exc).__name__
        )
        st.session_state.upload_review_notice = {
            "type": "error",
            "message": "Unable to submit the review.",
        }
        return
    if response.ok:
        result = response.json()
        st.session_state.upload_review_notice = {
            "type": "warning" if result.get("warning") else "success",
            "message": result.get("warning")
            or (
                "Record approved and indexed."
                if decision == "approve"
                else "Record rejected."
            ),
        }
        st.session_state.pending_dataset_imports = []
        st.session_state.chat_upload_results = []
        st.session_state.pop(f"extracted_record_{import_id}", None)
        st.session_state.pop("dataset_review_reason", None)
        st.session_state.upload_file_nonce = (
            st.session_state.get("upload_file_nonce", 0) + 1
        )
        if decision == "approve":
            _load_existing_categories.clear()
    else:
        try:
            detail = response.json().get("detail")
        except (ValueError, AttributeError):
            detail = None
        st.session_state.upload_review_notice = {
            "type": "error",
            "message": detail or "Unable to review this record.",
        }


def _render_staging_form() -> None:
    with st.container(key="upload_staging_section"):
        existing_categories = _load_existing_categories()
        latest_category = st.session_state.get("latest_upload_category")
        current_category = st.session_state.get("upload_category")
        category_options: list[str] = []
        for candidate in [
            *existing_categories,
            latest_category,
            current_category,
        ]:
            if isinstance(candidate, str):
                cleaned = candidate.strip()
                if cleaned and cleaned not in category_options:
                    category_options.append(cleaned)
        if not category_options:
            category_options.append("upload")
        default_category = (
            latest_category
            or (existing_categories[0] if existing_categories else "upload")
        )
        default_index = (
            category_options.index(default_category)
            if default_category in category_options
            else 0
        )
        upload_category = (
            st.selectbox(
                "Category",
                options=category_options,
                index=default_index,
                key="upload_category",
                placeholder="Select or type a category",
                help=(
                    "Search an existing category or type a new one "
                    "(letters, digits, underscores, and hyphens only)."
                ),
                accept_new_options=True,
            )
            or ""
        ).strip()
        file_nonce = st.session_state.get("upload_file_nonce", 0)
        uploaded_file = st.file_uploader(
            "Upload sources for the new knowledge",
            type=["png", "jpg", "jpeg", "pdf", "txt", "csv", "md"],
            key=f"dataset_upload_file_{file_nonce}",
        )
        with st.container(key="upload_primary_actions"):
            extract_clicked = st.button(
                "Extract",
                disabled=uploaded_file is None or not upload_category,
                use_container_width=True,
                key="stage_dataset_upload",
            )
            refresh_clicked = st.button(
                "Refresh",
                use_container_width=True,
                key="refresh_pending_reviews",
            )
        status_slot = st.empty()
        if refresh_clicked:
            _load_existing_categories.clear()
            with status_slot:
                _load_pending_imports()
        if extract_clicked:
            with status_slot:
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
                            _load_existing_categories.clear()
                            st.success(
                                f"Staged {staged['record_key']} with "
                                f"{len(staged['changes'])} field change(s)."
                            )
                            _load_pending_imports()
                        else:
                            show_api_error(response, "Dataset extraction failed.")


def _render_review_queue(review_slot) -> None:
    pending_imports = st.session_state.get("pending_dataset_imports", [])
    if not pending_imports:
        review_slot.caption("No pending integrations.")
        return

    selected = max(pending_imports, key=lambda item: item.get("created_at", ""))
    reviewer = getpass.getuser()
    extracted = selected["extracted"]
    with review_slot.container(key=f"upload_review_card_{selected['id']}"):
        with st.expander(
            "Extracted record",
            expanded=False,
            key=f"extracted_record_{selected['id']}",
        ):
            if selected.get("filename"):
                file_url = f"{API_URL}/datasets/imports/{selected['id']}/file"
                st.link_button(
                    f"Open original file ({selected['filename']})", file_url
                )
            st.markdown(f"**Title:** {extracted.get('title', '')}")
            record_name = selected.get("record_key") or extracted.get("record_key", "")
            if record_name:
                st.markdown(f"**Record:** {record_name}")
            st.markdown(f"**Category:** {extracted.get('category', '')}")
            if extracted.get("effective_date"):
                st.markdown(f"**Effective date:** {extracted['effective_date']}")
            if extracted.get("summary"):
                st.markdown(f"**Summary:** {extracted['summary']}")
            for section in extracted.get("sections", []):
                st.markdown(f"**{section.get('heading', 'Section')}**")
                st.write(section.get("content", ""))
            if extracted.get("qa_pairs"):
                st.markdown("**Questions and answers**")
                for pair in extracted["qa_pairs"]:
                    st.markdown(f"**Q:** {pair.get('question', '')}")
                    st.markdown(f"**A:** {pair.get('answer', '')}")
        st.caption(f"Reviewing as **{reviewer}**")
        st.text_area(
            "Review note",
            key="dataset_review_reason",
            height=70,
        )
        with st.container(key=f"upload_review_actions_{selected['id']}"):
            st.button(
                "Approve",
                type="primary",
                use_container_width=True,
                key=f"approve_import_{selected['id']}",
                on_click=_submit_review,
                args=(selected["id"], "approve", reviewer),
            )
            st.button(
                "Reject",
                use_container_width=True,
                key=f"reject_import_{selected['id']}",
                on_click=_submit_review,
                args=(selected["id"], "reject", reviewer),
            )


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
        notice_slot = st.empty()
        if "pending_dataset_imports" not in st.session_state:
            _load_pending_imports()
        notice = st.session_state.pop("upload_review_notice", None)
        staged_results = st.session_state.get("chat_upload_results", [])
        if notice or staged_results:
            with notice_slot.container():
                if notice:
                    if notice["type"] == "error":
                        st.error(notice["message"])
                    elif notice["type"] == "warning":
                        st.warning(notice["message"])
                    else:
                        st.success(notice["message"])
                for staged in staged_results:
                    if staged.get("error"):
                        st.error(f"{staged['filename']}: {staged['error']}")
                    else:
                        st.success(
                            f"Staged {staged.get('record_key', staged.get('filename', 'record'))} "
                            f"with {len(staged.get('changes', []))} field change(s)."
                        )
        else:
            notice_slot.empty()
        _render_staging_form()
        review_slot = st.empty()
        _render_review_queue(review_slot)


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
