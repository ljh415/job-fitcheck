def build_message(materials: dict, bold) -> str:
    """알림 재료(dict)를 채널 공통 텍스트로 조립한다. bold()로 채널별 강조 문법만 주입."""
    if materials.get("kind") == "weekly_summary":
        return _build_weekly_summary(materials, bold)
    if materials.get("kind") == "nps_failure":
        return _build_nps_failure(materials, bold)
    return _build_analysis(materials, bold)


def _build_analysis(materials: dict, bold) -> str:
    title = materials["company"]
    if materials.get("job_title"):
        title += f" — {materials['job_title']}"
    header = [bold(f"✅ {title}")]
    if materials.get("score"):
        header.append(f"{materials['score']}점, {materials.get('label', '')}")
    blocks = ["\n".join(header)]

    if materials.get("strengths"):
        blocks.append(f"{bold('👍 강점')}: " + ", ".join(materials["strengths"]))
    if materials.get("gaps"):
        blocks.append(f"{bold('👎 갭')}: " + ", ".join(materials["gaps"]))

    extra = []
    if materials.get("jobplanet"):
        extra.append(f"⭐ 잡플래닛 {materials['jobplanet']}")
    if materials.get("employee_count"):
        extra.append(f"👥 임직원 {materials['employee_count']}")
    if extra:
        blocks.append("  ".join(extra))

    return "\n\n".join(blocks)


def _build_weekly_summary(materials: dict, bold) -> str:
    blocks = [f"{bold('📅 주간 지원 현황 요약')}\n{materials.get('period', '')}"]

    blocks.append(f"🆕 이번 주 신규 등록: {materials.get('new_count', 0)}건")

    status_counts = materials.get("status_counts") or {}
    if status_counts:
        counts = "\n".join(f"• {status}: {count}건" for status, count in status_counts.items())
        blocks.append(f"{bold('📊 상태별 현황')}\n{counts}")

    neglected = materials.get("neglected") or []
    if neglected:
        items = "\n".join(f"• {c['name']} ({c['status']}, {c['days']}일 경과)" for c in neglected)
        blocks.append(f"{bold('⏰ 방치된 항목 — 어떻게 진행중인가요?')}\n{items}")

    return "\n\n".join(blocks)


def _build_nps_failure(materials: dict, bold) -> str:
    lines = [bold(f"⚠️ 국민연금 갱신 실패{materials['progress']}"), materials["action"]]
    if materials.get("file"):
        lines.append(f"파일: {materials['file']}")
    lines.append(f"사유: {materials['reason']}")
    return "\n".join(lines)
