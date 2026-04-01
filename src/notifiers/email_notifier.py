import os
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import List, Optional
from ..logger import setup_logger

logger = setup_logger(__name__)

class EmailNotifier:

    def __init__(
        self,
        smtp_host: Optional[str] = None,
        smtp_port: Optional[int] = None,
        smtp_username: Optional[str] = None,
        smtp_password: Optional[str] = None,
        email_from: Optional[str] = None,
        smtp_use_tls: Optional[bool] = None,
        gmail_address: Optional[str] = None,
        gmail_app_password: Optional[str] = None,
        email_to: Optional[str] = None,
        email_to_separate: Optional[str] = None,
        email_to_separate_cc: Optional[str] = None,
    ):
        legacy_gmail_address = gmail_address or os.getenv("GMAIL_ADDRESS")
        legacy_gmail_password = gmail_app_password or os.getenv("GMAIL_APP_PASSWORD")
        resolved_email_to = email_to if email_to is not None else os.getenv("EMAIL_TO")
        resolved_email_to_separate = (
            email_to_separate if email_to_separate is not None else os.getenv("EMAIL_TO_SEPARATE")
        )
        resolved_email_to_separate_cc = (
            email_to_separate_cc
            if email_to_separate_cc is not None
            else os.getenv("EMAIL_TO_SEPARATE_CC")
        )

        self.smtp_host = smtp_host or os.getenv("SMTP_HOST") or (
            "smtp.gmail.com" if legacy_gmail_address else None
        )
        self.smtp_port = self._parse_port(smtp_port or os.getenv("SMTP_PORT")) or (
            587 if self.smtp_host else None
        )
        self.smtp_username = smtp_username or os.getenv("SMTP_USERNAME") or legacy_gmail_address
        self.smtp_password = smtp_password or os.getenv("SMTP_PASSWORD") or legacy_gmail_password
        self.email_from = email_from or os.getenv("EMAIL_FROM") or self.smtp_username
        self.email_to = self._parse_recipients(resolved_email_to)
        self.email_to_separate = self._parse_recipients(resolved_email_to_separate)
        self.email_to_separate_cc = self._parse_recipients(resolved_email_to_separate_cc)
        self.subject_prefix = os.getenv("EMAIL_SUBJECT_PREFIX", "AI News Digest").strip() or "AI News Digest"
        self.smtp_use_tls = self._parse_bool(
            smtp_use_tls if smtp_use_tls is not None else os.getenv("SMTP_USE_TLS", "true")
        )

        if not all([
            self.smtp_host,
            self.smtp_port,
            self.smtp_username,
            self.smtp_password,
            self.email_from,
        ]):
            logger.warning(
                "SMTP notifier not fully configured. "
                "Required: SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, EMAIL_FROM, "
                "plus at least one of EMAIL_TO or EMAIL_TO_SEPARATE"
            )
        elif not self._build_delivery_targets():
            logger.warning(
                "SMTP notifier missing recipients. Configure EMAIL_TO and/or EMAIL_TO_SEPARATE."
            )
        else:
            logger.info(
                f"EmailNotifier initialized with SMTP "
                f"(host: {self.smtp_host}, from: {self.email_from}, "
                f"group recipients: {len(self.email_to)}, separate recipients: {len(self.email_to_separate)}, "
                f"separate cc recipients: {len(self.email_to_separate_cc)})"
            )

    def send(self, content: str, subject: Optional[str] = None, language: str = "en") -> bool:
        if subject is None:
            today = datetime.now().strftime("%d %B %Y")
            lang_suffix = f" [{language.upper()}]" if language != "en" else ""
            subject = f"{self.subject_prefix} of {today}{lang_suffix}"

        if not all([
            self.smtp_host,
            self.smtp_port,
            self.smtp_username,
            self.smtp_password,
            self.email_from,
        ]):
            logger.error("SMTP notifier is not fully configured. Skipping email send.")
            return False

        try:
            html_content = self._create_html_email(content, subject)
            delivery_targets = self._build_delivery_targets()
            if not delivery_targets:
                logger.error("SMTP notifier has no recipients configured. Skipping email send.")
                return False

            with smtplib.SMTP(self.smtp_host, self.smtp_port) as server:
                server.ehlo()
                if self.smtp_use_tls:
                    server.starttls()
                    server.ehlo()
                server.login(self.smtp_username, self.smtp_password)
                for target in delivery_targets:
                    msg = self._build_message(
                        content=content,
                        html_content=html_content,
                        subject=subject,
                        recipients=target["recipients"],
                        display_to=target["display_to"],
                        cc_recipients=target["cc_recipients"],
                    )
                    logger.info(
                        f"Sending {target['label']} email via SMTP to {target['display_to']}"
                        f"{target['log_cc_suffix']} "
                        f"using {self.smtp_host}:{self.smtp_port}"
                    )
                    server.sendmail(self.email_from, target["smtp_recipients"], msg.as_string())

            logger.info("Email sent successfully via SMTP")
            return True

        except smtplib.SMTPAuthenticationError as exc:
            logger.error(
                f"SMTP authentication failed: {exc}. "
                "For Microsoft 365, make sure SMTP AUTH is enabled for the mailbox or tenant. "
                "If MFA is enabled, use an app password."
            )
            return False
        except Exception as exc:
            logger.error(f"Failed to send email via SMTP: {exc}", exc_info=True)
            return False

    def _parse_port(self, value: Optional[object]) -> Optional[int]:

        if value in (None, ""):
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            logger.warning(f"Invalid SMTP port '{value}', ignoring")
            return None

    def _parse_bool(self, value: object) -> bool:

        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("true", "1", "yes", "on")

    def _parse_recipients(self, value: Optional[str]) -> List[str]:

        if not value:
            return []
        normalized = value.replace(";", ",")
        return [item.strip() for item in normalized.split(",") if item.strip()]

    def _build_delivery_targets(self) -> List[dict]:

        targets = []

        if self.email_to:
            targets.append({
                "label": "group",
                "recipients": self.email_to,
                "display_to": ", ".join(self.email_to),
                "cc_recipients": [],
                "smtp_recipients": self.email_to,
                "log_cc_suffix": "",
            })

        if self.email_to_separate:
            targets.append({
                "label": "separate",
                "recipients": self.email_to_separate,
                "display_to": ", ".join(self.email_to_separate),
                "cc_recipients": self.email_to_separate_cc,
                "smtp_recipients": [*self.email_to_separate, *self.email_to_separate_cc],
                "log_cc_suffix": (
                    f" with cc {', '.join(self.email_to_separate_cc)}"
                    if self.email_to_separate_cc else ""
                ),
            })

        return targets

    def _build_message(
        self,
        content: str,
        html_content: str,
        subject: str,
        recipients: List[str],
        display_to: str,
        cc_recipients: List[str],
    ) -> MIMEMultipart:

        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = self.email_from
        msg["To"] = display_to
        if cc_recipients:
            msg["Cc"] = ", ".join(cc_recipients)

        part1 = MIMEText(content, "plain", "utf-8")
        part2 = MIMEText(html_content, "html", "utf-8")
        msg.attach(part1)
        msg.attach(part2)
        return msg

    def _create_html_email(self, content: str, subject: str) -> str:
        try:
            import markdown

            html_content = markdown.markdown(
                content,
                extensions=[
                    "nl2br",
                    "tables",
                    "fenced_code",
                    "sane_lists",
                ],
            )
        except ImportError:
            logger.warning("markdown library not installed, using basic HTML formatting")
            import html

            html_content = html.escape(content).replace("\n", "<br>\n")

        html = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <style>
                html {{
                    margin: 0;
                    padding: 0;
                    width: 100%;
                }}
                body {{
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', Helvetica, Arial, sans-serif;
                    line-height: 1.8;
                    color: #24292e;
                    margin: 0;
                    padding: 0;
                    background-color: #f6f8fa;
                    width: 100%;
                }}
                .email-shell {{
                    width: 100%;
                    padding: 16px;
                    box-sizing: border-box;
                }}
                .container {{
                    max-width: 760px;
                    width: 100%;
                    margin: 0 auto;
                    background-color: #ffffff;
                    border-radius: 8px;
                    padding: 28px 32px;
                    box-sizing: border-box;
                    box-shadow: 0 2px 8px rgba(0,0,0,0.1);
                }}
                .content {{
                    margin-top: 0;
                }}
                .content h1 {{
                    color: #0366d6;
                    font-size: 24px;
                    line-height: 1.25;
                    font-weight: 700;
                    margin-top: 0;
                    margin-bottom: 20px;
                    padding-bottom: 12px;
                    border-bottom: 3px solid #0366d6;
                    white-space: nowrap;
                    overflow-wrap: normal;
                    word-break: keep-all;
                }}
                .content h2 {{
                    color: #2c3e50;
                    font-size: 22px;
                    font-weight: 600;
                    margin-top: 35px;
                    margin-bottom: 18px;
                    padding-bottom: 10px;
                    border-bottom: 2px solid #e1e4e8;
                }}
                .content h3 {{
                    color: #24292e;
                    font-size: 18px;
                    font-weight: 600;
                    margin-top: 28px;
                    margin-bottom: 15px;
                    padding-left: 12px;
                    border-left: 4px solid #0366d6;
                }}
                .content h3 a {{
                    color: inherit !important;
                    text-decoration: none !important;
                    border-bottom: none !important;
                }}
                .content h3 a:hover {{
                    color: inherit !important;
                    border-bottom: none !important;
                }}
                .content h4 {{
                    color: #586069;
                    font-size: 16px;
                    font-weight: 600;
                    margin-top: 20px;
                    margin-bottom: 12px;
                }}
                .content p {{
                    margin: 15px 0;
                    line-height: 1.8;
                    color: #24292e;
                }}
                .content ul, .content ol {{
                    margin: 15px 0;
                    padding-left: 30px;
                }}
                .content li {{
                    margin: 10px 0;
                    line-height: 1.8;
                }}
                .content strong {{
                    font-weight: 600;
                    color: #0366d6;
                }}
                .content em {{
                    font-style: italic;
                    color: #586069;
                }}
                .content code {{
                    background-color: #f6f8fa;
                    padding: 3px 6px;
                    border-radius: 3px;
                    font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
                    font-size: 0.9em;
                    color: #d73a49;
                }}
                .content pre {{
                    background-color: #f6f8fa;
                    padding: 16px;
                    border-radius: 6px;
                    overflow-x: auto;
                    border: 1px solid #e1e4e8;
                }}
                .content pre code {{
                    background-color: transparent;
                    padding: 0;
                    color: #24292e;
                }}
                .content blockquote {{
                    margin: 20px 0;
                    padding: 10px 20px;
                    border-left: 4px solid #dfe2e5;
                    background-color: #f6f8fa;
                    color: #586069;
                }}
                .content hr {{
                    border: none;
                    border-top: 2px solid #e1e4e8;
                    margin: 30px 0;
                }}
                .content a {{
                    color: #0366d6;
                    text-decoration: none;
                    border-bottom: 1px solid transparent;
                    transition: border-bottom 0.2s;
                }}
                .content a:hover {{
                    border-bottom: 1px solid #0366d6;
                }}
                .content img {{
                    max-width: 100%;
                    height: auto;
                }}
                .content table {{
                    border-collapse: collapse;
                    width: 100%;
                    margin: 20px 0;
                }}
                .content th, .content td {{
                    border: 1px solid #e1e4e8;
                    padding: 10px 15px;
                    text-align: left;
                }}
                .content th {{
                    background-color: #f6f8fa;
                    font-weight: 600;
                }}
                @media only screen and (max-width: 640px) {{
                    .email-shell {{
                        padding: 8px !important;
                    }}
                    .container {{
                        padding: 20px 18px !important;
                        border-radius: 0 !important;
                    }}
                    .content h1 {{
                        font-size: 18px !important;
                        line-height: 1.3 !important;
                        margin-bottom: 16px !important;
                        padding-bottom: 10px !important;
                    }}
                    .content h2 {{
                        font-size: 19px !important;
                        margin-top: 28px !important;
                        margin-bottom: 14px !important;
                    }}
                    .content h3 {{
                        font-size: 17px !important;
                        margin-top: 22px !important;
                        margin-bottom: 12px !important;
                        padding-left: 10px !important;
                    }}
                    .content p,
                    .content li,
                    .content td,
                    .content th {{
                        font-size: 15px !important;
                        line-height: 1.65 !important;
                    }}
                    .content ul,
                    .content ol {{
                        padding-left: 22px !important;
                    }}
                }}
                @media only screen and (max-width: 420px) {{
                    .email-shell {{
                        padding: 0 !important;
                    }}
                    .container {{
                        padding: 16px 14px !important;
                    }}
                    .content h1 {{
                        font-size: 16px !important;
                        letter-spacing: -0.2px !important;
                    }}
                }}
            </style>
        </head>
        <body>
            <div class="email-shell">
                <div class="container">
                    <div class="content">
                        {html_content}
                    </div>
                </div>
            </div>
        </body>
        </html>
        """
        return html
