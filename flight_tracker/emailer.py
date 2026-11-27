"""Responsive HTML and plain-text email builder and SMTP sender."""

from __future__ import annotations

import html
import smtplib
from datetime import datetime
from email.message import EmailMessage

from flight_tracker.config import SmtpConfig
from flight_tracker.models import (
    DealCategory,
    FlightLeg,
    NotificationReason,
    ProviderStatus,
    RoundTripOffer,
)

_BG_WEEKDAYS_SHORT = ("Пон", "Вт", "Ср", "Чет", "Пет", "Съб", "Нед")


def _format_duration(minutes: int | None, estimated: bool) -> str:
    if minutes is None:
        return ""
    h, m = divmod(minutes, 60)
    prefix = "~" if estimated else ""
    if h and m:
        return f"{prefix}{h}ч {m:02d}м"
    if h:
        return f"{prefix}{h}ч"
    return f"{prefix}{m}м"


def _format_leg_line(leg: FlightLeg) -> str:
    dep_str = leg.departure_dt.strftime("%H:%M")
    if leg.arrival_dt is not None:
        arr_prefix = "~" if leg.arrival_estimated else ""
        arr_str = f"{arr_prefix}{leg.arrival_dt.strftime('%H:%M')}"
        day_diff = (leg.arrival_dt.date() - leg.departure_dt.date()).days
        if day_diff > 0:
            arr_str += f" (+{day_diff}д)"
    else:
        arr_str = "?"
    dur_str = _format_duration(leg.duration_minutes, leg.arrival_estimated)
    dur_part = f" ({dur_str})" if dur_str else ""
    fn_part = f" · {leg.flight_number}" if leg.flight_number else ""
    alt_part = ""
    if leg.alt_departure_times:
        alt_part = f" [още полети за деня: {', '.join(leg.alt_departure_times)} — цената е за най-евтиния]"
    return (
        f"{leg.origin} {dep_str} → {leg.destination} {arr_str}{dur_part}"
        f" · {leg.airline}{fn_part} · {leg.price_eur:.2f} EUR{alt_part}"
    )


def _format_date_range(offer: RoundTripOffer) -> str:
    d_out = offer.outbound.departure_dt.date()
    d_in = offer.inbound.departure_dt.date()
    wd_out = _BG_WEEKDAYS_SHORT[d_out.weekday()]
    wd_in = _BG_WEEKDAYS_SHORT[d_in.weekday()]
    nights_lbl = "нощувка" if offer.nights == 1 else "нощувки"
    if offer.workdays_needed == 0:
        wd_lbl = "0 раб. дни (празник)"
    elif offer.workdays_needed == 1:
        wd_lbl = "1 раб. ден"
    else:
        wd_lbl = f"{offer.workdays_needed} раб. дни"
    return (
        f"{wd_out} {d_out.strftime('%d.%m.%Y')} – "
        f"{wd_in} {d_in.strftime('%d.%m.%Y')} · "
        f"{offer.nights} {nights_lbl} · {wd_lbl}"
    )


def build_subject(offers: list[RoundTripOffer]) -> str:
    """Build an informative Bulgarian email subject summarizing deals and lowest price."""
    total = len(offers)
    very_good = sum(1 for o in offers if o.category == DealCategory.VERY_GOOD)
    min_price = min(o.total_price_eur for o in offers)
    noun = "уикенд полет" if total == 1 else "уикенд полета"
    top_part = f" | {very_good} топ" if very_good else ""
    return f"✈️ {total} {noun} от София (от {min_price:.2f} EUR{top_part})"


def _render_offer_card_html(offer: RoundTripOffer) -> str:
    dest = offer.destination_info
    title = f"{dest.city} ({dest.iata})"
    if dest.country:
        title += f", {dest.country}"
    if dest.name and dest.name.lower() != dest.city.lower():
        title += f" — {dest.name}"

    if offer.notification_reason == NotificationReason.PRICE_DROP and offer.previous_price_eur:
        badge = (
            f'<span style="display:inline-block;background:#dcfce7;color:#166534;'
            f'font-size:12px;font-weight:700;padding:2px 8px;border-radius:12px;">'
            f'↓ {offer.previous_price_eur:.2f} → {offer.total_price_eur:.2f} EUR</span>'
        )
    elif offer.notification_reason == NotificationReason.NEW:
        badge = (
            '<span style="display:inline-block;background:#dbeafe;color:#1e40af;'
            'font-size:12px;font-weight:700;padding:2px 8px;border-radius:12px;">НОВА</span>'
        )
    else:
        badge = (
            '<span style="display:inline-block;background:#f3f4f6;color:#374151;'
            'font-size:12px;font-weight:700;padding:2px 8px;border-radius:12px;">ТЕСТ</span>'
        )

    holiday_html = ""
    if offer.holiday_names:
        h_text = html.escape(", ".join(offer.holiday_names))
        holiday_html = (
            f'<div style="margin-top:6px;">'
            f'<span style="display:inline-block;background:#fef3c7;color:#92400e;'
            f'font-size:12px;font-weight:600;padding:2px 8px;border-radius:10px;">'
            f'🇧🇬 Празник: {h_text}</span></div>'
        )

    eff_str = ""
    if offer.effective_hours_at_destination is not None:
        prefix = "~" if offer.effective_hours_estimated else ""
        eff_str = f" · 🕒 {prefix}{offer.effective_hours_at_destination:.0f} ч. на място"

    buttons_html = " ".join(
        f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener noreferrer" '
        f'style="display:inline-block;background:#0f62fe;color:#ffffff;text-decoration:none;'
        f'font-weight:600;font-size:13px;padding:8px 14px;border-radius:6px;margin-right:8px;margin-top:6px;">'
        f'{html.escape(label)} ↗</a>'
        for label, url in offer.booking_urls
    )

    accent = "#16a34a" if offer.category == DealCategory.VERY_GOOD else "#64748b"
    return f"""
    <div style="border:1px solid #e2e8f0;border-left:4px solid {accent};border-radius:8px;padding:14px 16px;margin-bottom:12px;background:#ffffff;">
      <table width="100%" cellpadding="0" cellspacing="0" border="0">
        <tr>
          <td style="font-size:16px;font-weight:700;color:#0f172a;vertical-align:top;">
            {html.escape(title)}
          </td>
          <td align="right" style="white-space:nowrap;vertical-align:top;">
            <span style="font-size:18px;font-weight:800;color:#0f172a;">{offer.total_price_eur:.2f} EUR</span>
          </td>
        </tr>
      </table>
      <div style="margin-top:4px;">{badge}</div>
      {holiday_html}
      <div style="margin-top:8px;font-size:13px;color:#334155;font-weight:600;">
        📅 {html.escape(_format_date_range(offer))}{html.escape(eff_str)}
      </div>
      <div style="margin-top:8px;font-size:13px;color:#1e293b;line-height:1.55;">
        <div>🛫 <strong>Отиване:</strong> {html.escape(_format_leg_line(offer.outbound))}</div>
        <div>🛬 <strong>Връщане:</strong> {html.escape(_format_leg_line(offer.inbound))}</div>
      </div>
      <div style="margin-top:6px;font-size:12px;color:#64748b;">
        Официален източник: {html.escape(" + ".join(offer.sources))}
      </div>
      <div style="margin-top:8px;">
        {buttons_html}
      </div>
    </div>
    """


def build_email_bodies(
    offers: list[RoundTripOffer],
    provider_statuses: list[ProviderStatus],
    checked_at: datetime,
) -> tuple[str, str, str]:
    """Return `(subject, html_body, text_body)` for the given offers."""
    subject = build_subject(offers)
    very_good = [o for o in offers if o.category == DealCategory.VERY_GOOD]
    normal = [o for o in offers if o.category == DealCategory.NORMAL]

    new_cnt = sum(1 for o in offers if o.notification_reason == NotificationReason.NEW)
    drop_cnt = sum(1 for o in offers if o.notification_reason == NotificationReason.PRICE_DROP)
    min_price = min(o.total_price_eur for o in offers)
    checked_str = checked_at.strftime("%d.%m.%Y %H:%M (%Z)")

    status_badges = []
    for st in provider_statuses:
        if not st.enabled:
            continue
        if st.ok and not st.error:
            status_badges.append(f"✅ {st.name} ({st.offers_found})")
        elif st.ok and st.error:
            status_badges.append(f"⚠️ {st.name}: {st.error}")
        else:
            status_badges.append(f"❌ {st.name}: {st.error or 'грешка'}")
    status_line = " · ".join(status_badges)

    def _section_html(heading: str, items: list[RoundTripOffer]) -> str:
        if not items:
            return ""
        cards = "\n".join(_render_offer_card_html(o) for o in items)
        return f"""
        <h2 style="font-size:17px;color:#0f172a;margin:22px 0 10px 0;border-bottom:1px solid #e2e8f0;padding-bottom:6px;">
          {html.escape(heading)} ({len(items)})
        </h2>
        {cards}
        """

    html_body = f"""<!DOCTYPE html>
<html lang="bg">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(subject)}</title>
</head>
<body style="margin:0;padding:0;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;color:#0f172a;">
  <div style="max-width:680px;margin:0 auto;padding:16px;">
    <div style="background:#0f172a;color:#ffffff;border-radius:10px;padding:18px 20px;margin-bottom:16px;">
      <div style="font-size:20px;font-weight:800;">✈️ Евтини уикенд полети от София (SOF)</div>
      <div style="margin-top:6px;font-size:13px;color:#cbd5e1;">
        Намерени оферти: <strong>{len(offers)}</strong>
        (нови: {new_cnt}, поевтинели: {drop_cnt}) · Най-ниска цена: <strong>{min_price:.2f} EUR</strong>
      </div>
      <div style="margin-top:4px;font-size:12px;color:#94a3b8;">
        Проверка: {html.escape(checked_str)}
      </div>
      <div style="margin-top:6px;font-size:12px;color:#cbd5e1;">
        {html.escape(status_line)}
      </div>
    </div>

    {_section_html("⭐ Много добри оферти (удобни часове)", very_good)}
    {_section_html("✅ Нормални оферти", normal)}

    <div style="margin-top:20px;padding:12px;text-align:center;font-size:11px;color:#64748b;">
      Всички цени и линкове са директно от официалните сайтове на авиокомпаниите (базова тарифа за 1 възрастен, отиване + връщане).
    </div>
  </div>
</body>
</html>
"""

    # Plain-text fallback
    lines: list[str] = [
        f"Евтини уикенд полети от София (SOF) — {checked_str}",
        f"Общо: {len(offers)} (нови: {new_cnt}, поевтинели: {drop_cnt}) | Най-ниска цена: {min_price:.2f} EUR",
        f"Източници: {status_line}",
        "",
    ]

    def _append_section_text(heading: str, items: list[RoundTripOffer]) -> None:
        if not items:
            return
        lines.append(f"=== {heading} ({len(items)}) ===")
        for o in items:
            d = o.destination_info
            tag = "НОВА"
            if o.notification_reason == NotificationReason.PRICE_DROP and o.previous_price_eur:
                tag = f"СПАД {o.previous_price_eur:.2f} -> {o.total_price_eur:.2f} EUR"
            elif o.notification_reason == NotificationReason.FORCED:
                tag = "ТЕСТ"
            lines.append(f"* {d.city} ({d.iata}), {d.country} — {o.total_price_eur:.2f} EUR [{tag}]")
            lines.append(f"  Дати: {_format_date_range(o)}")
            if o.effective_hours_at_destination is not None:
                p = "~" if o.effective_hours_estimated else ""
                lines.append(f"  Време на място: {p}{o.effective_hours_at_destination:.0f} ч.")
            if o.holiday_names:
                lines.append(f"  Празник: {', '.join(o.holiday_names)}")
            lines.append(f"  Отиване: {_format_leg_line(o.outbound)}")
            lines.append(f"  Връщане: {_format_leg_line(o.inbound)}")
            for lbl, url in o.booking_urls:
                lines.append(f"  {lbl}: {url}")
            lines.append("")

    _append_section_text("⭐ Много добри оферти", very_good)
    _append_section_text("✅ Нормални оферти", normal)

    return subject, html_body, "\n".join(lines)


def send_email(subject: str, html_body: str, text_body: str, smtp_cfg: SmtpConfig) -> None:
    """Send an HTML email (with plain-text fallback) via SMTP."""
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{smtp_cfg.from_name} <{smtp_cfg.user}>"
    msg["To"] = smtp_cfg.recipient
    msg.set_content(text_body, subtype="plain", charset="utf-8")
    msg.add_alternative(html_body, subtype="html", charset="utf-8")

    if smtp_cfg.port == 465:
        with smtplib.SMTP_SSL(smtp_cfg.host, smtp_cfg.port, timeout=30) as server:
            server.login(smtp_cfg.user, smtp_cfg.password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(smtp_cfg.host, smtp_cfg.port, timeout=30) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(smtp_cfg.user, smtp_cfg.password)
            server.send_message(msg)
