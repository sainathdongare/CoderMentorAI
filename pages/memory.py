"""Memory Management page for viewing, editing, deleting, and auditing student memories."""

from __future__ import annotations

import streamlit as st

from memory_service import (
    VALID_MEMORY_STATUSES,
    VALID_MEMORY_TYPES,
    MemoryValidationError,
    delete_memory,
    edit_memory,
    export_memories_json,
    get_memory_audit_history,
    import_memories_json,
    list_memories,
)


def render_memory_page(student_id: int = 1) -> None:
    """Render the student's persistent learning memory manager."""
    st.title("Memory Manager")
    st.caption(
        "Inspect, edit, or delete what CodeMentor AI remembers about your strengths, "
        "weaknesses, mistake patterns, and learning preferences."
    )

    c1, c2 = st.columns(2)
    with c1:
        status_filter = st.selectbox(
            "Status Filter",
            options=["active", "resolved", "superseded", "all"],
            index=0,
            key="mem_status_filter",
        )
    with c2:
        type_filter = st.selectbox(
            "Type Filter",
            options=["all"] + sorted(VALID_MEMORY_TYPES),
            index=0,
            key="mem_type_filter",
        )

    statuses = ("active", "resolved", "superseded") if status_filter == "all" else (status_filter,)
    memories = list_memories(
        student_id,
        agent_name="memory_manager",
        acting_student_id=student_id,
        statuses=statuses,
        memory_type=None if type_filter == "all" else type_filter,
    )

    if not memories:
        st.info(
            "No memories match the current filter yet. Solve challenges or chat with the "
            "AI Tutor to build your personalized learning memory."
        )
    else:
        for mem in memories:
            mem_id = int(mem["id"])
            badge = f"{mem['memory_type'].upper()} · {mem['topic']} · {mem['status']}"
            with st.container(border=True):
                st.markdown(f"**{badge}** (confidence: `{mem['confidence']:.2f}`, seen: `{mem['occurrence_count']}x`)")
                st.write(mem["summary"])
                st.caption(f"Key: `{mem['memory_key']}` · Source: `{mem.get('model_source', 'rule_based')}`")

                with st.expander("Edit or Delete", expanded=False):
                    with st.form(key=f"edit_mem_form_{mem_id}"):
                        new_summary = st.text_area("Summary", value=mem["summary"], height=70)
                        col_a, col_b, col_c = st.columns(3)
                        new_topic = col_a.text_input("Topic", value=mem["topic"])
                        type_opts = sorted(VALID_MEMORY_TYPES)
                        new_type = col_b.selectbox(
                            "Type",
                            options=type_opts,
                            index=type_opts.index(mem["memory_type"]) if mem["memory_type"] in type_opts else 0,
                        )
                        status_opts = sorted(VALID_MEMORY_STATUSES - {"deleted"})
                        new_status = col_c.selectbox(
                            "Status",
                            options=status_opts,
                            index=status_opts.index(mem["status"]) if mem["status"] in status_opts else 0,
                        )
                        save_btn = st.form_submit_button("Save Changes", type="primary")
                        if save_btn:
                            edit_memory(
                                mem_id,
                                student_id,
                                summary=new_summary.strip(),
                                topic=new_topic.strip(),
                                memory_type=new_type,
                                status=new_status,
                                agent_name="memory_manager",
                                acting_student_id=student_id,
                            )
                            st.success("Memory updated.")
                            st.rerun()

                    if st.button("Delete Memory", key=f"del_mem_{mem_id}"):
                        delete_memory(
                            mem_id,
                            student_id,
                            agent_name="memory_manager",
                            acting_student_id=student_id,
                            reason="deleted via Memory Manager UI",
                        )
                        st.warning("Memory deleted and tombstoned (will not be recreated from old chats).")
                        st.rerun()

    st.divider()
    st.subheader("Portable JSON Export & Import")
    exp_col, imp_col = st.columns(2)
    with exp_col:
        include_hist = st.checkbox("Include resolved/superseded memories", value=False, key="mem_exp_inactive")
        exported_str = export_memories_json(
            student_id,
            agent_name="memory_manager",
            acting_student_id=student_id,
            include_inactive=include_hist,
        )
        st.download_button(
            label="Export Memories (JSON)",
            data=exported_str,
            file_name=f"codementor_memories_student_{student_id}.json",
            mime="application/json",
            use_container_width=True,
        )
    with imp_col:
        uploaded = st.file_uploader("Import Memories (JSON)", type=["json"], key="mem_import_uploader")
        if uploaded is not None and st.button("Import Uploaded JSON", type="primary", use_container_width=True):
            try:
                raw_text = uploaded.read().decode("utf-8")
                res = import_memories_json(
                    student_id,
                    raw_text,
                    agent_name="memory_manager",
                    acting_student_id=student_id,
                )
                st.success(
                    f"Imported {res['imported']} memories "
                    f"({res['created']} created, {res['merged']} merged, "
                    f"{res['skipped_tombstoned']} skipped by tombstone)."
                )
                st.rerun()
            except (MemoryValidationError, UnicodeDecodeError) as exc:
                st.error(f"Import failed: {exc}")

    st.divider()
    with st.expander("Change History (Audit Log)", expanded=False):
        history = get_memory_audit_history(
            student_id,
            agent_name="memory_manager",
            acting_student_id=student_id,
            limit=30,
        )
        if not history:
            st.caption("No memory changes recorded yet.")
        else:
            for entry in history:
                st.markdown(
                    f"- `{entry['created_at']}` **{entry['action'].upper()}** "
                    f"`{entry['memory_key']}` by `{entry['actor']}` — {entry.get('reason', '')}"
                )
