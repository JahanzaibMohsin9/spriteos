"""Micro-App #1: Vault Brief (Box + Pinecone zero-secret personal doc intelligence)."""

from __future__ import annotations

import importlib
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from app.connectors.partners import box_adapter, pinecone_adapter, workos_adapter
from app.microapps import vault_brief_health


def check_vault_brief_health() -> tuple[bool, str]:
    """Dynamically reload mutable health file so real disk corruption/restore is live."""
    importlib.reload(vault_brief_health)
    return bool(vault_brief_health.MODULE_HEALTHY), str(vault_brief_health.CORRUPTION_REASON)


def _assert_healthy() -> None:
    healthy, reason = check_vault_brief_health()
    if not healthy:
        raise HTTPException(
            status_code=500,
            detail={
                "error": "VAULT_BRIEF_CRASHED",
                "message": reason or "Vault Brief runtime module corrupted on Sprite disk.",
                "recovery_action": "Click 'Rewind Whole Linux OS (~300ms)' to restore Checkpoint v0.",
            },
        )


async def list_vault_files() -> dict[str, Any]:
    _assert_healthy()
    files = await box_adapter.list_files()
    return {"status": "healthy", "files": files, "count": len(files)}


async def add_vault_document(filename: str, content: str) -> dict[str, Any]:
    """Save a user-provided document to durable external Box state + index in Pinecone."""
    _assert_healthy()
    clean_name = filename.strip() or "Custom_Personal_Note.txt"
    if not clean_name.endswith((".txt", ".md")):
        clean_name += ".txt"
    saved = await box_adapter.save_report(clean_name, content.strip())
    memory = await pinecone_adapter.upsert(
        record_id=f"mem_doc_{saved['id']}",
        text=f"{clean_name}: {content.strip()[:280]}",
        source_app="vault-brief",
        metadata={"file_id": saved["id"], "user_added": True},
    )
    await workos_adapter.record_audit_event(
        action="spriteos.vault_brief.document_added",
        actor="owner@spriteos",
        target=f"box:{saved['id']}",
        metadata={"filename": clean_name},
    )
    return {"status": "saved", "file": saved, "pinecone_memory": memory}


async def analyze_vault_documents() -> dict[str, Any]:
    """Run deterministic Python financial/anomaly analysis over real Box files + upsert to Pinecone."""
    _assert_healthy()
    all_files = await box_adapter.list_files()
    # Exclude previously generated audit briefs so repeated runs are idempotent & never compound totals!
    files = [
        f
        for f in all_files
        if f.get("name") != "SpriteOS_Holiday_Audit_Brief.md"
        and not str(f.get("name", "")).startswith("SpriteOS_Audit_")
    ]

    flagged_items: list[dict[str, Any]] = []
    total_flagged = 0.0

    for f in files:
        content = f.get("content", "")
        amounts = [float(m.replace(",", "")) for m in re.findall(r"\$([0-9,]+(?:\.[0-9]{2})?)", content)]
        pct_hikes = [float(p) for p in re.findall(r"\+([0-9]+(?:\.[0-9]+)?)%", content)]
        max_amt = max(amounts) if amounts else 0.0
        max_hike = max(pct_hikes) if pct_hikes else 0.0

        reasons: list[str] = []
        if max_hike > 5.0:
            reasons.append(f"Price increase +{max_hike:.1f}% exceeds 5% threshold")
        if max_amt > 100.0:
            reasons.append(f"Amount ${max_amt:,.2f} exceeds $100 alert rule")

        if reasons:
            total_flagged += max_amt
            flagged_items.append(
                {
                    "file_id": f["id"],
                    "file_name": f["name"],
                    "max_amount": max_amt,
                    "max_hike_pct": max_hike,
                    "reasons": reasons,
                }
            )

    summary_lines = [
        f"# SpriteOS Vault Brief — {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        f"Scanned {len(files)} Box documents inside isolated Sprite (0 secrets in VM).",
        f"Flagged {len(flagged_items)} actionable items totaling ${total_flagged:,.2f}:",
        "",
    ]
    for item in flagged_items:
        summary_lines.append(f"- **{item['file_name']}**: {'; '.join(item['reasons'])}")

    report_md = "\n".join(summary_lines)
    saved = await box_adapter.save_report("SpriteOS_Holiday_Audit_Brief.md", report_md)

    mem_text = (
        f"Vault Brief audit found {len(flagged_items)} flagged items across {len(files)} Box files: "
        + "; ".join(f"{i['file_name']} (${i['max_amount']:,.2f})" for i in flagged_items)
    )
    memory = await pinecone_adapter.upsert(
        record_id=f"mem_audit_{int(datetime.now(timezone.utc).timestamp())}",
        text=mem_text,
        source_app="vault-brief",
        metadata={"flagged_count": len(flagged_items), "box_report_id": saved["id"]},
    )

    await workos_adapter.record_audit_event(
        action="spriteos.vault_brief.analyzed",
        actor="agent@spriteos",
        target=f"box:{saved['id']}",
        metadata={"flagged_count": len(flagged_items)},
    )

    return {
        "status": "completed",
        "files_scanned": len(files),
        "flagged_items": flagged_items,
        "total_flagged_usd": round(total_flagged, 2),
        "saved_box_report": saved,
        "pinecone_memory": memory,
        "report_markdown": report_md,
    }


async def search_cross_app_memory(query: str) -> dict[str, Any]:
    _assert_healthy()
    matches = await pinecone_adapter.query(query, top_k=5)
    return {"query": query, "matches": matches}
