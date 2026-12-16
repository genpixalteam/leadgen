"""Genpixel email signature renderer (HTML + plain-text + local preview).

Reads sender configuration from D:\\leadgen\\.env (or environment variables) and
renders an email-client-safe HTML signature alongside a plain-text fallback.
"""

from __future__ import annotations

import argparse
import base64
import html
import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_ENV_PATH = ROOT_DIR / ".env"
BRAND_DIR = ROOT_DIR / "assets" / "brand"
DEFAULT_LOGO_PNG = BRAND_DIR / "genpixel-mark.png"
DEFAULT_LOGO_SVG = BRAND_DIR / "genpixel-mark.svg"

DEFAULTS: dict[str, str] = {
    "SENDER_NAME": "Genpixel Team",
    "SENDER_TITLE": "Web Design & Digital Studio",
    "SENDER_BRAND": "Genpixel",
    "SENDER_WEBSITE": "https://genpixel-portfolio.netlify.app/",
    "SENDER_PHONE": "",
    "REPLY_TO": "",
    "GMAIL_USER": "",
    "SIGNATURE_LOGO_MODE": "cid",
    "SIGNATURE_LOGO_URL": "",
}


def load_env_file(env_path: Path | None = None) -> dict[str, str]:
    """Parse key=value pairs from a .env file without mutating os.environ."""
    path = env_path or DEFAULT_ENV_PATH
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            values[key] = val
    return values


def load_signature_config(
    env_path: Path | None = None, overrides: dict[str, str] | None = None
) -> dict[str, str]:
    """Build signature config from defaults -> .env -> os.environ -> overrides."""
    cfg = dict(DEFAULTS)
    file_vals = load_env_file(env_path)
    for k in DEFAULTS:
        if k in file_vals and file_vals[k] != "":
            cfg[k] = file_vals[k]
        elif os.environ.get(k):
            cfg[k] = os.environ[k]
    if overrides:
        for k, v in overrides.items():
            if v is not None:
                cfg[k] = str(v)
    return cfg


def resolve_logo_src(
    cfg: dict[str, str], *, preview: bool = False
) -> tuple[str | None, Path | None]:
    """Return (img_src, cid_file_path) based on SIGNATURE_LOGO_MODE."""
    mode = (cfg.get("SIGNATURE_LOGO_MODE") or "cid").strip().lower()
    if mode == "none":
        return None, None
    if mode == "url":
        url = (cfg.get("SIGNATURE_LOGO_URL") or "").strip()
        return (url or None), None

    # Default: cid mode (inline PNG for Gmail/Outlook; data URI for browser preview)
    if preview:
        if DEFAULT_LOGO_PNG.exists():
            b64 = base64.b64encode(DEFAULT_LOGO_PNG.read_bytes()).decode("ascii")
            return f"data:image/png;base64,{b64}", None
        if DEFAULT_LOGO_SVG.exists():
            b64 = base64.b64encode(DEFAULT_LOGO_SVG.read_bytes()).decode("ascii")
            return f"data:image/svg+xml;base64,{b64}", None
        return None, None

    if DEFAULT_LOGO_PNG.exists():
        return "cid:genpixel-mark", DEFAULT_LOGO_PNG
    return None, None


def render_signature_html(
    cfg: dict[str, str], logo_src: str | None = None
) -> str:
    """Render a horizontal card-style, email-safe HTML signature for Genpixel."""
    name = (cfg.get("SENDER_NAME") or "Genpixel Team").strip()
    title = (cfg.get("SENDER_TITLE") or "").strip()
    if title.lower() == name.lower():
        title = ""
    brand = html.escape(cfg.get("SENDER_BRAND") or "Genpixel")
    website = (cfg.get("SENDER_WEBSITE") or "").strip()
    phone = (cfg.get("SENDER_PHONE") or "").strip()
    contact_email = (
        cfg.get("REPLY_TO") or cfg.get("GMAIL_USER") or ""
    ).strip()

    logo_cell = ""
    if logo_src:
        safe_src = html.escape(logo_src, quote=True)
        logo_img = (
            f'<img src="{safe_src}" alt="{brand}" width="72" height="72" '
            'style="display:block;border:0;outline:none;text-decoration:none;width:72px;height:72px;border-radius:14px;">'
        )
        if website:
            safe_url = html.escape(website, quote=True)
            logo_inner = f'<a href="{safe_url}" target="_blank" style="text-decoration:none;">{logo_img}</a>'
        else:
            logo_inner = logo_img
        logo_cell = (
            '<td valign="middle" align="center" '
            'style="padding:12px 16px 12px 14px;">'
            f"{logo_inner}"
            "</td>"
        )

    lines_html: list[str] = [
        f'<div style="font-size:15px;line-height:20px;font-weight:700;color:#141916;">{html.escape(name)}</div>'
    ]
    if title:
        lines_html.append(
            f'<div style="font-size:13px;line-height:19px;color:#4B5563;margin-top:2px;">{html.escape(title)}</div>'
        )
    if website:
        safe_url = html.escape(website, quote=True)
        display_url = html.escape(
            website.removeprefix("https://").removeprefix("http://").rstrip("/")
        )
        lines_html.append(
            f'<div style="font-size:13px;line-height:19px;margin-top:3px;">'
            f'<a href="{safe_url}" target="_blank" '
            'style="color:#059669;text-decoration:none;font-weight:600;">'
            f"{display_url}</a></div>"
        )
    if contact_email:
        safe_mail = html.escape(contact_email, quote=True)
        lines_html.append(
            f'<div style="font-size:13px;line-height:19px;margin-top:2px;">'
            f'<a href="mailto:{safe_mail}" '
            'style="color:#374151;text-decoration:none;">'
            f"{html.escape(contact_email)}</a></div>"
        )
    if phone:
        phone_parts = [p.strip() for p in phone.split("/") if p.strip()]
        phone_links = [
            f'<a href="tel:{html.escape(p.replace(" ", ""), quote=True)}" '
            'style="color:#374151;text-decoration:none;white-space:nowrap;">'
            f"{html.escape(p)}</a>"
            for p in phone_parts
        ]
        lines_html.append(
            '<div style="font-size:13px;line-height:19px;color:#374151;margin-top:2px;">'
            + ' <span style="color:#9CA3AF;">/</span> '.join(phone_links)
            + "</div>"
        )

    return f"""<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin-top:20px;border-collapse:separate;border:1px solid #E5E7EB;border-radius:10px;background-color:#FAFAFA;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <tr>
    {logo_cell}
    <td valign="middle" style="padding:12px 18px 12px 14px;border-left:2px solid #10B981;">
      {"".join(lines_html)}
    </td>
  </tr>
</table>"""


def render_signature_text(cfg: dict[str, str]) -> str:
    """Render plain-text signature fallback."""
    name = (cfg.get("SENDER_NAME") or "Genpixel Team").strip()
    lines = ["--", name]
    title = (cfg.get("SENDER_TITLE") or "").strip()
    if title and title.lower() != name.lower():
        lines.append(title)
    website = (cfg.get("SENDER_WEBSITE") or "").strip()
    if website:
        lines.append(website)
    contact_email = (
        cfg.get("REPLY_TO") or cfg.get("GMAIL_USER") or ""
    ).strip()
    if contact_email:
        lines.append(contact_email)
    phone = (cfg.get("SENDER_PHONE") or "").strip()
    if phone:
        lines.append(phone)
    return "\n".join(lines)


def build_email_html(
    body_text: str, cfg: dict[str, str], logo_src: str | None = None
) -> str:
    """Combine plain body text and HTML signature into an email-ready HTML document."""
    paragraphs = [
        f"<p style=\"margin:0 0 12px 0;font-size:14px;line-height:22px;color:#1F2937;\">"
        f"{html.escape(block).replace(chr(10), '<br>')}</p>"
        for block in body_text.strip().split("\n\n")
        if block.strip()
    ]
    sig_html = render_signature_html(cfg, logo_src=logo_src)
    return (
        '<!doctype html><html><body style="margin:0;padding:16px;'
        "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;"
        'background-color:#FFFFFF;color:#1F2937;">'
        f"{''.join(paragraphs)}"
        f"{sig_html}"
        "</body></html>"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Preview the Genpixel email signature.")
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Write data/signature_preview.html and print the plain-text signature.",
    )
    parser.add_argument(
        "--out",
        default=str(ROOT_DIR / "data" / "signature_preview.html"),
        help="Output HTML preview path.",
    )
    args = parser.parse_args()

    cfg = load_signature_config()
    logo_src, _ = resolve_logo_src(cfg, preview=True)
    sample_body = (
        "Hi Delhi Express team,\n\n"
        "I noticed your restaurant listing in Vadodara doesn't have a website yet. "
        "We help local businesses launch fast, modern websites that bring in more Google searches and calls.\n\n"
        "Open to a quick 10-minute chat this week?"
    )
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        build_email_html(sample_body, cfg, logo_src=logo_src), encoding="utf-8"
    )

    print(f"Preview HTML written to: {out_path}")
    print("\nPlain-text signature:\n")
    print(render_signature_text(cfg))


if __name__ == "__main__":
    main()
