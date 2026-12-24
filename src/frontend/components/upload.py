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
        remaining = [
            item
            for item in st.session_state.get("pending_dataset_imports", [])
            if item.get("id") != import_id
        ]
        st.session_state.pending_dataset_imports = remaining
        st.session_state.pop(f"extracted_record_{import_id}", None)
        st.session_state.pop("dataset_review_reason", None)
        if not remaining:
            st.session_state.chat_upload_results = []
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


def _submit_batch_review(
    import_ids: list[str], decision: str, reviewer: str
) -> None:
    review_reason = st.session_state.get("dataset_review_reason", "")
    try:
        response = requests.post(
            f"{API_URL}/datasets/imports/review-batch",
            json={
                "import_ids": import_ids,
                "decision": decision,
                "reviewer": reviewer,
                "reason": review_reason,
            },
            timeout=180,
        )
    except requests.RequestException as exc:
        issue_logger.error(
            "Dataset batch review request failed: %s", type(exc).__name__
        )
        st.session_state.upload_review_notice = {
            "type": "error",
            "message": "Unable to submit the batch review.",
        }
        return
    if not response.ok:
        try:
            detail = response.json().get("detail")
        except (ValueError, AttributeError):
            detail = None
        st.session_state.upload_review_notice = {
            "type": "error",
            "message": detail or "Unable to review these records.",
        }
        return

    result = response.json()
    results = result.get("results", [])
    succeeded_ids = {item["import_id"] for item in results if item.get("ok")}
    failed_items = [item for item in results if not item.get("ok")]

    remaining = [
        item
        for item in st.session_state.get("pending_dataset_imports", [])
        if item.get("id") not in succeeded_ids
    ]
    st.session_state.pending_dataset_imports = remaining
    for import_id in succeeded_ids:
        st.session_state.pop(f"extracted_record_{import_id}", None)
    st.session_state.pop("dataset_review_reason", None)
    if not remaining:
        st.session_state.chat_upload_results = []
        st.session_state.upload_file_nonce = (
            st.session_state.get("upload_file_nonce", 0) + 1
        )
    if decision == "approve" and succeeded_ids:
        _load_existing_categories.clear()

    if failed_items:
        reasons = "; ".join(
            item.get("error") or "Review failed." for item in failed_items
        )
        st.session_state.upload_review_notice = {
            "type": "warning" if succeeded_ids else "error",
            "message": (
                f"Processed {len(succeeded_ids)} of {len(results)} records "
                f"({len(failed_items)} failed): {reasons}"
            ),
        }
    elif result.get("warning"):
        st.session_state.upload_review_notice = {
            "type": "warning",
            "message": result["warning"],
        }
    else:
        st.session_state.upload_review_notice = {
            "type": "success",
            "message": (
                f"Approved and indexed {len(succeeded_ids)} record(s)."
                if decision == "approve"
                else f"Rejected {len(succeeded_ids)} record(s)."
            ),
        }


def _extract_uploaded_files(
    uploaded_files: list, upload_category: str, status_slot
) -> list[dict]:
    results: list[dict] = []
    total = len(uploaded_files)
    succeeded = False
    with status_slot.container():
        progress_bar = st.progress(0.0) if total > 1 else None
        status_text = st.empty()
        for index, uploaded_file in enumerate(uploaded_files, start=1):
            label = (
                f"Extracting ({index}/{total}): {uploaded_file.name}..."
                if total > 1
                else f"Extracting {uploaded_file.name}..."
            )
            status_text.caption(label)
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
                results.append(
                    {
                        "filename": uploaded_file.name,
                        "error": "Unable to reach the dataset import service.",
                    }
                )
            else:
                if response.ok:
                    staged = response.json()
                    succeeded = True
                    results.append(
                        {
                            "filename": uploaded_file.name,
                            "record_key": staged.get(
                                "record_key", uploaded_file.name
                            ),
                            "changes": staged.get("changes", []),
                        }
                    )
                else:
                    try:
                        detail = response.json().get("detail")
                    except (ValueError, AttributeError):
                        detail = None
                    results.append(
                        {
                            "filename": uploaded_file.name,
                            "error": detail or "Dataset extraction failed.",
                        }
                    )
            if progress_bar is not None:
                progress_bar.progress(index / total)
        status_text.empty()

    st.session_state.chat_upload_results = results
    if succeeded:
        st.session_state.latest_upload_category = upload_category
        _load_existing_categories.clear()
        st.session_state.upload_file_nonce = (
            st.session_state.get("upload_file_nonce", 0) + 1
        )
        _load_pending_imports()
    return results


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
        uploaded_files = (
            st.file_uploader(
                "Upload sources for the new knowledge",
                type=["png", "jpg", "jpeg", "pdf", "txt", "csv", "md"],
                accept_multiple_files=True,
                key=f"dataset_upload_file_{file_nonce}",
            )
            or []
        )
        extract_label = (
            f"Extract ({len(uploaded_files)})"
            if len(uploaded_files) > 1
            else "Extract"
        )
        with st.container(key="upload_primary_actions"):
            extract_clicked = st.button(
                extract_label,
                disabled=not uploaded_files or not upload_category,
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
            st.session_state.chat_upload_results = []
            with status_slot:
                _load_pending_imports()
        if extract_clicked:
            _extract_uploaded_files(
                uploaded_files, upload_category, status_slot
            )
            st.rerun()


def _render_extracted_record_details(selected: dict) -> None:
    extracted = selected["extracted"]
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
        for index, pair in enumerate(extracted["qa_pairs"], start=1):
            question = (pair.get("question") or "").strip()
            answer_lines = [
                line.strip()
                for line in (pair.get("answer") or "").splitlines()
                if line.strip()
            ]
            suffix = "  \n" + "  \n".join(answer_lines) if answer_lines else ""
            st.markdown(f"**Question {index}:** {question}{suffix}")


def _render_review_queue(review_slot) -> None:
    pending_imports = st.session_state.get("pending_dataset_imports", [])
    if not pending_imports:
        review_slot.caption("No pending integrations.")
        return

    ordered_imports = sorted(
        pending_imports,
        key=lambda item: item.get("created_at", ""),
        reverse=True,
    )
    reviewer = getpass.getuser()
    if len(ordered_imports) == 1:
        selected = ordered_imports[0]
        with review_slot.container(key=f"upload_review_card_{selected['id']}"):
            with st.expander(
                "Extracted record",
                expanded=False,
                key=f"extracted_record_{selected['id']}",
            ):
                _render_extracted_record_details(selected)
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
        return

    import_ids = [item["id"] for item in ordered_imports]
    with review_slot.container(key="upload_review_queue"):
        st.caption(
            f"{len(ordered_imports)} pending integrations · Reviewing as **{reviewer}**"
        )
        st.text_area(
            "Review note",
            key="dataset_review_reason",
            height=70,
        )
        with st.container(key="upload_review_actions_batch"):
            st.button(
                f"Approve all ({len(ordered_imports)})",
                type="primary",
                use_container_width=True,
                key="approve_all_imports",
                on_click=_submit_batch_review,
                args=(import_ids, "approve", reviewer),
            )
            st.button(
                f"Reject all ({len(ordered_imports)})",
                use_container_width=True,
                key="reject_all_imports",
                on_click=_submit_batch_review,
                args=(import_ids, "reject", reviewer),
            )
        for item in ordered_imports:
            with st.container(key=f"upload_review_card_{item['id']}"):
                label = (
                    item.get("filename")
                    or item.get("record_key")
                    or item["extracted"].get("title")
                    or item["id"]
                )
                with st.expander(
                    f"Extracted record — {label}",
                    expanded=False,
                    key=f"extracted_record_{item['id']}",
                ):
                    _render_extracted_record_details(item)
                with st.container(key=f"upload_review_actions_{item['id']}"):
                    st.button(
                        "Approve",
                        type="primary",
                        use_container_width=True,
                        key=f"approve_import_{item['id']}",
                        on_click=_submit_review,
                        args=(item["id"], "approve", reviewer),
                    )
                    st.button(
                        "Reject",
                        use_container_width=True,
                        key=f"reject_import_{item['id']}",
                        on_click=_submit_review,
                        args=(item["id"], "reject", reviewer),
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
            "×",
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
                if len(staged_results) == 1:
                    staged = staged_results[0]
                    if staged.get("error"):
                        st.error(f"{staged['filename']}: {staged['error']}")
                    else:
                        st.success(
                            f"Staged {staged.get('record_key', staged.get('filename', 'record'))} "
                            f"with {len(staged.get('changes', []))} field change(s)."
                        )
                elif len(staged_results) > 1:
                    ok_items = [
                        item for item in staged_results if not item.get("error")
                    ]
                    err_items = [
                        item for item in staged_results if item.get("error")
                    ]
                    if ok_items and not err_items:
                        total_changes = sum(
                            len(item.get("changes", [])) for item in ok_items
                        )
                        names = ", ".join(
                            item.get("record_key")
                            or item.get("filename", "record")
                            for item in ok_items
                        )
                        st.success(
                            f"Staged {len(ok_items)} files "
                            f"({total_changes} field change(s)): {names}"
                        )
                    elif ok_items and err_items:
                        st.warning(
                            f"Staged {len(ok_items)} of {len(staged_results)} files "
                            f"({len(err_items)} failed)."
                        )
                        for item in err_items:
                            st.error(f"{item['filename']}: {item['error']}")
                    else:
                        for item in err_items:
                            st.error(f"{item['filename']}: {item['error']}")
        else:
            notice_slot.empty()
        _render_staging_form()
        review_slot = st.empty()
        _render_review_queue(review_slot)


def render_upload_surfaces() -> None:
    with st.container(key="open_upload_popup"):
        if st.button(
            "+",
            key="open_upload_panel_action",
        ):
            st.session_state.knowledge_upload_open = not st.session_state.get(
                "knowledge_upload_open", False
            )
            st.rerun()
    if st.session_state.get("knowledge_upload_open", False):
        render_upload_popup()
