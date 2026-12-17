"""Personal-email HTML and plain-text renderer for D:\\leadgen.

Visual design:
- Arial / Helvetica, 15px body, 13px signature, 1.5 line-height, max-width 560px
- Text #1F2937, secondary #4B5563, links #047857, white background #FFFFFF
- Bold CTA on its own line
- Stacked vertical signature with NO box: thin divider, optional 40px logo,
  name, company, WhatsApp link, portfolio link, then opt-out line
- Inline CSS + Outlook MSO conditional wrapper + 360px mobile safety
"""

from __future__ import annotations

import argparse
import base64
import html
import re
from pathlib import Path
from typing import Any

from backend.storage.settings_store import ENV_PATH, load_env_values, load_settings

ROOT_DIR = Path(__file__).resolve().parents[2]
BRAND_DIR = ROOT_DIR / "assets" / "brand"
DEFAULT_LOGO_PNG = BRAND_DIR / "genpixel-mark.png"
DEFAULT_LOGO_SVG = BRAND_DIR / "genpixel-mark.svg"

OPT_OUT_LINE = 'Not for you? Reply "no" and I won\'t email again.'
FONT_STACK = "Arial, Helvetica, sans-serif"


def _whatsapp_href(number: str) -> str:
    digits = re.sub(r"[^0-9]", "", number or "")
    return f"https://wa.me/{digits}" if digits else ""


def _display_url(url: str) -> str:
    return (url or "").strip().removeprefix("https://").removeprefix("http://").rstrip("/")


def load_signature_config(
    env_path: Path | None = None, overrides: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Load unified settings dict (compat wrapper around settings_store)."""
    cfg = load_settings(env_path=env_path or ENV_PATH)
    if overrides:
        for k, v in overrides.items():
            if v is not None:
                cfg[k] = v
    return cfg


def resolve_logo_src(
    cfg: dict[str, Any], *, preview: bool = False
) -> tuple[str | None, Path | None]:
    """Resolve logo (img_src, local_png_path) honoring show_logo and SIGNATURE_LOGO_MODE."""
    if not cfg.get("show_logo", True):
        return None, None

    env = load_env_values()
    mode = str(cfg.get("logo_mode") or env.get("SIGNATURE_LOGO_MODE") or "none").strip().lower()
    if mode in {"none", "off", "false", "0", ""}:
        return None, None

    if mode == "cid":
        if preview and DEFAULT_LOGO_PNG.exists():
            b64 = base64.b64encode(DEFAULT_LOGO_PNG.read_bytes()).decode("ascii")
            return f"data:image/png;base64,{b64}", None
        if DEFAULT_LOGO_PNG.exists():
            return "cid:genpixel-mark", DEFAULT_LOGO_PNG
        return None, None

    url = (
        str(cfg.get("logo_url") or "").strip()
        or (env.get("SIGNATURE_LOGO_URL") or "").strip()
    )
    return (url or None), None


def render_signature_html(
    cfg: dict[str, Any], logo_src: str | None = None
) -> str:
    """Render lightweight borderless stacked personal signature + optional opt-out footer."""
    colors = cfg.get("colors") or {}
    text_color = html.escape(str(colors.get("text") or "#1F2937"))
    sec_color = html.escape(str(colors.get("secondary") or "#4B5563"))
    link_color = html.escape(str(colors.get("link") or "#047857"))

    name = str(cfg.get("sender_name") or "Genpixel Team").strip()
    company = str(cfg.get("company") or "Genpixel").strip()
    include_links = bool(cfg.get("include_links_in_signature", True))
    include_opt_out = bool(cfg.get("include_opt_out_line", True))
    website = str(cfg.get("portfolio_link") or "").strip() if include_links else ""
    whatsapp = str(cfg.get("whatsapp_number") or "").strip() if include_links else ""
    contact_email = str(cfg.get("sender_email") or "").strip()

    logo_cell = ""
    if logo_src:
        safe_src = html.escape(logo_src, quote=True)
        logo_img = (
            f'<img src="{safe_src}" alt="{html.escape(company or name)}" width="40" height="40" '
            'style="display:block;border:0;outline:none;text-decoration:none;width:40px;height:40px;border-radius:8px;">'
        )
        if website:
            safe_url = html.escape(website, quote=True)
            logo_inner = f'<a href="{safe_url}" target="_blank" style="text-decoration:none;">{logo_img}</a>'
        else:
            logo_inner = logo_img
        logo_cell = (
            '<td valign="top" style="padding:0 12px 0 0;">'
            f"{logo_inner}"
            "</td>"
        )

    lines_html: list[str] = [
        f'<div style="font-size:15px;line-height:20px;font-weight:700;color:{text_color};">{html.escape(name)}</div>'
    ]
    if company and company.lower() != name.lower():
        lines_html.append(
            f'<div style="font-size:13px;line-height:19px;color:{sec_color};margin-top:2px;">{html.escape(company)}</div>'
        )
    if website:
        safe_url = html.escape(website, quote=True)
        disp = html.escape(_display_url(website))
        lines_html.append(
            f'<div style="font-size:13px;line-height:19px;margin-top:3px;word-break:break-word;">'
            f'<a href="{safe_url}" target="_blank" '
            f'style="color:{link_color};text-decoration:none;font-weight:600;">'
            f"{disp}</a></div>"
        )
    if contact_email:
        if include_links:
            safe_mail = html.escape(contact_email, quote=True)
            lines_html.append(
                f'<div style="font-size:13px;line-height:19px;margin-top:2px;">'
                f'<a href="mailto:{safe_mail}" '
                f'style="color:{sec_color};text-decoration:none;">'
                f"{html.escape(contact_email)}</a></div>"
            )
        else:
            lines_html.append(
                f'<div style="font-size:13px;line-height:19px;color:{sec_color};margin-top:2px;">'
                f"{html.escape(contact_email)}</div>"
            )
    if whatsapp:
        wa_parts = [p.strip() for p in whatsapp.split("/") if p.strip()]
        wa_links = []
        for p in wa_parts:
            wa_href = _whatsapp_href(p)
            if wa_href:
                wa_links.append(
                    f'<a href="{html.escape(wa_href, quote=True)}" target="_blank" '
                    f'style="color:{link_color};text-decoration:none;display:inline-block;">{html.escape(p)}</a>'
                )
        if wa_links:
            lines_html.append(
                f'<div style="font-size:13px;line-height:19px;color:{sec_color};margin-top:2px;word-break:break-word;">'
                f'WhatsApp: '
                + ' <span style="color:#9CA3AF;">/</span> '.join(wa_links)
                + "</div>"
            )

    sig_html = (
        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        f'style="margin-top:16px;border-top:1px solid #E5E7EB;padding-top:12px;font-family:{FONT_STACK};">'
        f"<tr>{logo_cell}"
        f'<td valign="top" style="font-family:{FONT_STACK};">'
        f'{"".join(lines_html)}'
        f"</td></tr></table>"
    )
    opt_out_html = (
        f'<div style="font-family:{FONT_STACK};font-size:12px;line-height:1.5;color:{sec_color};margin-top:12px;">'
        f"{html.escape(OPT_OUT_LINE)}</div>"
        if include_opt_out
        else ""
    )
    return sig_html + opt_out_html


def render_signature_text(cfg: dict[str, Any]) -> str:
    """Render plain-text stacked signature + optional opt-out footer."""
    name = str(cfg.get("sender_name") or "Genpixel Team").strip()
    company = str(cfg.get("company") or "Genpixel").strip()
    contact_email = str(cfg.get("sender_email") or "").strip()
    include_links = bool(cfg.get("include_links_in_signature", True))
    include_opt_out = bool(cfg.get("include_opt_out_line", True))
    whatsapp = str(cfg.get("whatsapp_number") or "").strip() if include_links else ""
    portfolio = str(cfg.get("portfolio_link") or "").strip() if include_links else ""

    lines = ["--", name]
    if company and company.lower() != name.lower():
        lines.append(company)
    if portfolio:
        lines.append(portfolio)
    if contact_email:
        lines.append(contact_email)
    if whatsapp:
        wa_parts = [p.strip() for p in whatsapp.split("/") if p.strip()]
        if wa_parts:
            formatted = [
                f"{p} ({_whatsapp_href(p)})" if _whatsapp_href(p) else p
                for p in wa_parts
            ]
            lines.append(f"WhatsApp: {' / '.join(formatted)}")
    if include_opt_out:
        lines.append("")
        lines.append(OPT_OUT_LINE)
    return "\n".join(lines)


def build_email_plain(body_text: str, cfg: dict[str, Any]) -> str:
    """Combine body text, signature, and opt-out line for multipart/alternative plain text."""
    body = (body_text or "").strip()
    if OPT_OUT_LINE in body:
        sig = render_signature_text({**cfg, "include_opt_out_line": False})
    else:
        sig = render_signature_text(cfg)
    return f"{body}\n\n{sig}" if body else sig


def build_email_html(
    body_text: str,
    cfg: dict[str, Any],
    logo_src: str | None = None,
    *,
    subject: str = "",
) -> str:
    """Render Gmail + Outlook safe HTML email (15px Arial/Helvetica, max-width 560px)."""
    colors = cfg.get("colors") or {}
    text_color = html.escape(str(colors.get("text") or "#1F2937"))
    bg_color = html.escape(str(colors.get("background") or "#FFFFFF"))

    body_clean = (body_text or "").strip()
    blocks = [b.strip() for b in body_clean.split("\n\n") if b.strip()]
    paragraphs_html: list[str] = []
    for idx, block in enumerate(blocks):
        escaped = html.escape(block).replace("\n", "<br>")
        is_cta = idx == len(blocks) - 1 and block.endswith("?")
        weight = "font-weight:700;" if is_cta else "font-weight:400;"
        paragraphs_html.append(
            f'<p style="margin:0 0 14px 0;font-family:{FONT_STACK};font-size:15px;'
            f'line-height:1.5;color:{text_color};{weight}">{escaped}</p>'
        )

    sig_cfg = {**cfg, "include_opt_out_line": False} if OPT_OUT_LINE in body_clean else cfg
    sig_html = render_signature_html(sig_cfg, logo_src=logo_src)
    escaped_subject = html.escape((subject or "").strip())

    return (
        "<!doctype html>"
        '<html lang="en">'
        "<head>"
        '<meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
        f"<title>{escaped_subject}</title>"
        "</head>"
        f'<body style="margin:0;padding:0;background-color:{bg_color};color:{text_color};'
        f'font-family:{FONT_STACK};-webkit-text-size-adjust:100%;-ms-text-size-adjust:100%;">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="background-color:{bg_color};width:100%;border-collapse:collapse;">'
        "<tr>"
        '<td align="left" style="padding:16px 12px;">'
        '<!--[if mso]><table role="presentation" width="560" align="left" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->'
        f'<div style="max-width:560px;width:100%;margin:0;font-family:{FONT_STACK};'
        f'font-size:15px;line-height:1.5;color:{text_color};">'
        f"{''.join(paragraphs_html)}"
        f"{sig_html}"
        "</div>"
        "<!--[if mso]></td></tr></table><![endif]-->"
        "</td>"
        "</tr>"
        "</table>"
        "</body>"
        "</html>"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Preview the personal-style email signature.")
    parser.add_argument("--out", default=str(ROOT_DIR / "data" / "signature_preview.html"))
    args = parser.parse_args()

    cfg = load_signature_config()
    logo_src, _ = resolve_logo_src(cfg, preview=True)
    sample_body = (
        "Hi Aroma team,\n\n"
        "I noticed Aroma Kitchen doesn't have a website listed online yet. "
        "Without that fixed, diners searching Google can't browse your menu or reserve a table directly.\n\n"
        "I build fast, mobile-friendly restaurant sites with clear menus and direct table or order links.\n\n"
        "Can I make a sample for Aroma Kitchen and send it over?"
    )
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(build_email_html(sample_body, cfg, logo_src=logo_src), encoding="utf-8")
    print(f"Preview HTML written to: {out_path}")
    print("\nPlain-text email:\n")
    print(build_email_plain(sample_body, cfg))


if __name__ == "__main__":
    main()
