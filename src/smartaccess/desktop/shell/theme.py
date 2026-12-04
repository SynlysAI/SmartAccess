"""浅色客户端主题。"""

from __future__ import annotations

CANVAS = "#F5F7FA"
SURFACE = "#FFFFFF"
SURFACE_ALT = "#FAFBFC"
SURFACE_MUTED = "#F0F3F8"
BORDER = "#E2E8F0"
BORDER_LIGHT = "#EBEBEF"
BORDER_STRONG = "#CBD5E1"
TEXT = "#111827"
TEXT_MUTED = "#4B5B73"
TEXT_SUBTLE = "#7A8798"
PRIMARY = "#2563EB"
PRIMARY_HOVER = "#1D4ED8"
PRIMARY_PRESSED = "#1E40AF"
PRIMARY_SOFT = "#E8F1FF"
SUCCESS = "#0F9F6E"
WARNING = "#C77900"
DANGER = "#DC2626"
DANGER_SOFT = "#FFF1F2"
SUCCESS_SOFT = "#ECFDF5"
SUCCESS_BORDER = "#A7F3D0"
WARNING_SOFT = "#FFFBEB"
WARNING_BORDER = "#FDE68A"
INFO_SOFT = "#EFF6FF"
INFO_BORDER = "#BFDBFE"
DANGER_BORDER = "#FECDD3"
SHADOW = "rgba(15, 23, 42, 0.06)"


def build_qss() -> str:
    """构建 Qt 样式表。

    Returns:
        Qt QSS 样式表。
    """

    return f"""
QWidget {{
    background-color: {CANVAS};
    color: {TEXT};
    font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
}}
QMainWindow, QMainWindow > QWidget {{
    background-color: {CANVAS};
}}
QFrame#TopBar {{
    background-color: {SURFACE};
    border-bottom: 1px solid {BORDER_STRONG};
}}
QPushButton#Ghost {{
    background: transparent;
    color: {TEXT_SUBTLE};
    border: none;
    font-size: 17px;
    padding: 4px 10px;
}}
QPushButton#Ghost:hover {{
    background: {SURFACE_MUTED};
    color: {TEXT};
}}
QPushButton#Ghost:checked {{
    color: {PRIMARY};
}}
QFrame#Card, QFrame#RightPanel {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QFrame#SectionCard {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QLabel#AppTitle {{
    font-size: 18px;
    font-weight: 700;
    color: {TEXT};
    background: transparent;
}}
QLabel#PageTitle {{
    font-size: 22px;
    font-weight: 700;
    color: {TEXT};
    background: transparent;
}}
QLabel#PageHint, QLabel#SectionTitle {{
    color: {TEXT_MUTED};
    background: transparent;
}}
QLabel#StatusPill {{
    color: {TEXT_MUTED};
    background: {SURFACE_MUTED};
    border: 1px solid {BORDER_STRONG};
    border-radius: 9px;
    padding: 2px 10px;
    font-size: 12px;
    font-weight: 600;
}}
QLabel#StatusPill[state="running"] {{
    color: {SUCCESS};
    background: #ECFDF5;
    border: 1px solid #A7F3D0;
}}
QLabel#StatusPill[state="error"] {{
    color: {DANGER};
    background: {DANGER_SOFT};
    border: 1px solid #FECDD3;
}}
QLabel#StatusPill[state="warning"] {{
    color: {WARNING};
    background: #FFFBEB;
    border: 1px solid #FDE68A;
}}
QLabel#StatusPill[state="info"] {{
    color: {PRIMARY_HOVER};
    background: {INFO_SOFT};
    border: 1px solid {INFO_BORDER};
}}
QLabel#StatusPill[compact="true"] {{
    padding: 1px 7px;
    font-size: 11px;
    border-radius: 8px;
}}
QLabel#FormError {{
    color: #B42318;
    background: #FFF1F2;
    border: 1px solid #FECDD3;
    border-radius: 5px;
    padding: 6px 8px;
}}
QLabel#AiBusyLabel {{
    background: {PRIMARY_SOFT};
    color: {PRIMARY_HOVER};
    border: 1px solid {PRIMARY};
    border-radius: 6px;
    padding: 8px 10px;
    font-weight: 700;
}}
QWidget#AiBusyOverlay {{
    background: {PRIMARY_SOFT};
    border: 1px solid {PRIMARY};
    border-radius: 6px;
}}
QLabel#AiBusyOverlayLabel {{
    background: transparent;
    color: {PRIMARY_HOVER};
    font-weight: 700;
}}
QFrame#NavPanel {{
    background: {SURFACE};
    border-right: 1px solid {BORDER};
}}
QListWidget#NavList {{
    background: {SURFACE};
    border: none;
    padding: 8px 8px;
    outline: 0;
}}
QListWidget#NavList::item {{
    min-height: 34px;
    padding: 6px 10px 6px 20px;
    margin: 2px 0px;
    border-radius: 8px;
    color: {TEXT_MUTED};
    border-left: 3px solid transparent;
}}
QListWidget#NavList::item:hover {{
    background: {SURFACE_ALT};
    color: {TEXT};
}}
QListWidget#NavList::item:selected {{
    background: {PRIMARY_SOFT};
    color: {PRIMARY_HOVER};
    border-left: 3px solid {PRIMARY};
    font-weight: 700;
}}
QPushButton#VersionButton {{
    background: transparent;
    color: {TEXT_SUBTLE};
    border: none;
    border-radius: 4px;
    padding: 3px 12px;
    min-height: 14px;
    font-size: 11px;
    font-weight: 500;
    text-align: left;
}}
QPushButton#VersionButton:hover {{
    background: {SURFACE_MUTED};
    color: {PRIMARY_HOVER};
}}
QPushButton {{
    background: {PRIMARY};
    color: #ffffff;
    border: 1px solid {PRIMARY};
    border-radius: 6px;
    padding: 6px 16px;
    min-height: 18px;
    font-weight: 600;
}}
QPushButton:hover {{
    background: {PRIMARY_HOVER};
    border-color: {PRIMARY_HOVER};
}}
QPushButton:pressed {{
    background: {PRIMARY_PRESSED};
    border-color: {PRIMARY_PRESSED};
}}
QPushButton:disabled {{
    background: {SURFACE_MUTED};
    color: {TEXT_SUBTLE};
    border-color: {BORDER};
}}
QPushButton#Secondary {{
    background: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER_STRONG};
}}
QPushButton#Secondary:hover {{
    background: {SURFACE_ALT};
    border-color: {PRIMARY};
    color: {PRIMARY_HOVER};
}}
QPushButton#Danger {{
    background: {DANGER_SOFT};
    color: {DANGER};
    border: 1px solid #FDA4AF;
}}
QPushButton#Danger:hover {{
    background: #FFE4E6;
    border-color: {DANGER};
}}
QPushButton#TableAction {{
    background: {SURFACE};
    color: {PRIMARY_HOVER};
    border: 1px solid {BORDER_STRONG};
    border-radius: 11px;
    padding: 0px;
    min-width: 22px;
    min-height: 22px;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#TableAction:hover {{
    border-color: {PRIMARY};
    background: {PRIMARY_SOFT};
}}
QPushButton#TableToolbarButton {{
    background: {SURFACE};
    color: {TEXT_MUTED};
    border: 1px solid {BORDER_STRONG};
    border-radius: 5px;
    padding: 3px 10px;
    min-height: 20px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#TableToolbarButton:hover {{
    background: {SURFACE_ALT};
    border-color: {PRIMARY};
    color: {PRIMARY_HOVER};
}}
QPushButton#TableDanger {{
    background: {DANGER_SOFT};
    color: {DANGER};
    border: 1px solid #FDA4AF;
    border-radius: 11px;
    padding: 0px;
    min-width: 22px;
    min-height: 22px;
    font-size: 14px;
    font-weight: 700;
}}
QPushButton#TableDanger:hover {{
    background: #FFE4E6;
    border-color: {DANGER};
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit, QTextBrowser {{
    background: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER_STRONG};
    border-radius: 6px;
    padding: 4px 10px;
    selection-background-color: {PRIMARY_SOFT};
    selection-color: {TEXT};
}}
QTableWidget QLineEdit {{
    padding-top: 2px;
    padding-bottom: 2px;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1px solid {PRIMARY};
}}
QLineEdit[readOnly="true"] {{
    background: {SURFACE_MUTED};
    color: {TEXT_MUTED};
    border: 1px solid {BORDER};
}}
QLineEdit[readOnly="true"]:focus {{
    border: 1px solid {BORDER};
}}
QLineEdit[validationState="valid"] {{
    border: 1px solid {SUCCESS};
    background: #F0FDF4;
}}
QLineEdit[validationState="invalid"] {{
    border: 1px solid {DANGER};
    background: {DANGER_SOFT};
}}
QPlainTextEdit#WorkflowResult {{
    background: {SURFACE_ALT};
    border: 1px solid {BORDER};
}}
QComboBox::drop-down {{
    width: 20px;
    border-left: 1px solid {BORDER};
    background: {SURFACE_ALT};
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
}}
QComboBox#TableComboBox::drop-down, QComboBox#ConditionMode::drop-down {{
    width: 20px;
}}
QComboBox#TableComboBox, QComboBox#ConditionMode {{
    padding-left: 6px;
    padding-right: 6px;
}}
QDoubleSpinBox#TableSpinBox,
QDoubleSpinBox#ConditionTimeout,
QDoubleSpinBox#ConditionConfidence {{
    padding: 2px 2px 2px 6px;
}}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    width: 18px;
    background: {SURFACE_ALT};
    border-left: 1px solid {BORDER};
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-position: top right;
    border-top-right-radius: 6px;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-position: bottom right;
    border-bottom-right-radius: 6px;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
    background: {PRIMARY_SOFT};
}}
QCheckBox {{
    background: transparent;
    spacing: 6px;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {BORDER_STRONG};
    background: {SURFACE};
}}
QCheckBox::indicator:checked {{
    background: {PRIMARY};
    border-color: {PRIMARY};
    image: none;
}}
QListWidget {{
    background: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    outline: 0;
}}
QListWidget::item {{
    min-height: 30px;
    padding: 6px 10px;
    border-radius: 5px;
}}
QListWidget::item:selected {{
    background: {PRIMARY_SOFT};
    color: {PRIMARY_HOVER};
}}
QTableWidget {{
    background: {SURFACE};
    alternate-background-color: #FBFCFE;
    color: {TEXT};
    border: none;
    border-radius: 0px;
    gridline-color: {BORDER_LIGHT};
    selection-background-color: {PRIMARY_SOFT};
    selection-color: {TEXT};
}}
QTableWidget::item {{
    padding: 6px 8px;
    border-bottom: 1px solid {BORDER_LIGHT};
}}
QTableWidget::item:selected {{
    background: {PRIMARY_SOFT};
    color: {TEXT};
}}
QHeaderView::section {{
    background: {SURFACE_ALT};
    color: {TEXT_MUTED};
    border: none;
    border-bottom: 1px solid {BORDER_LIGHT};
    padding: 5px 10px;
    font-weight: 700;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER_STRONG};
    border-radius: 5px;
    min-height: 28px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {BORDER_STRONG};
    border-radius: 5px;
    min-width: 28px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0px;
    height: 0px;
}}
QSplitter::handle {{
    background: transparent;
}}
QSplitter::handle:horizontal {{
    width: 8px;
}}
QTabWidget::pane {{
    border: none;
    background: transparent;
    top: 0px;
}}
QTabBar::tab {{
    background: transparent;
    color: {TEXT_SUBTLE};
    border: none;
    border-bottom: 2px solid transparent;
    padding: 6px 14px;
    margin-right: 4px;
    font-weight: 600;
}}
QTabBar::tab:hover {{
    color: {TEXT};
}}
QTabBar::tab:selected {{
    color: {PRIMARY};
    border-bottom: 2px solid {PRIMARY};
}}
QStatusBar {{
    background: {SURFACE};
    color: {TEXT_MUTED};
    border-top: 1px solid {BORDER};
}}
QGraphicsView#RoiCanvas {{
    background: {SURFACE_MUTED};
    border: none;
    border-radius: 8px;
}}

/* ------------------------------------------------------------------ evolution */
QScrollArea#EvoScroll {{
    background: transparent;
    border: none;
}}
QScrollArea#EvoScroll > QWidget > QWidget {{
    background: transparent;
}}
QScrollArea#EvoTabScroll {{
    background: transparent;
    border: none;
}}
QScrollArea#EvoTabScroll > QWidget > QWidget {{
    background: transparent;
}}
QFrame#EvoDetailCard {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QLabel#EvoEyebrow {{
    color: {TEXT_SUBTLE};
    font-size: 11px;
    font-weight: 600;
    background: transparent;
}}
QLabel#EvoHeadline {{
    color: {TEXT};
    font-size: 20px;
    font-weight: 700;
    background: transparent;
}}
QLabel#EvoBody {{
    color: {TEXT};
    font-size: 13px;
    background: transparent;
}}
QLabel#EvoMeta {{
    color: {TEXT_MUTED};
    font-size: 12px;
    background: transparent;
}}
QLabel#EvoMicro {{
    color: {TEXT_SUBTLE};
    font-size: 11px;
    background: transparent;
}}
QLabel#EvoMono {{
    color: {TEXT_SUBTLE};
    font-family: "JetBrains Mono", "Cascadia Mono", Consolas, Menlo, monospace;
    font-size: 11px;
    background: transparent;
}}
QLabel#EvoSectionTitle {{
    color: {TEXT};
    font-size: 14px;
    font-weight: 700;
    background: transparent;
}}
QLabel#EvoSectionMeta {{
    color: {TEXT_SUBTLE};
    font-size: 11px;
    background: transparent;
}}
QLabel#EvoStatusCaption {{
    color: {TEXT_SUBTLE};
    font-size: 10px;
    font-weight: 600;
    background: transparent;
}}
QLabel#EvoStatusValue {{
    color: {TEXT};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}

QFrame#EvoSummaryBand {{
    border-radius: 8px;
    border: 1px solid {BORDER};
    border-left: 3px solid {BORDER_STRONG};
    background: {SURFACE_ALT};
}}
QFrame#EvoSummaryBand[tone="warning"] {{
    background: {WARNING_SOFT};
    border: 1px solid {WARNING_BORDER};
    border-left: 3px solid {WARNING};
}}
QFrame#EvoSummaryBand[tone="info"] {{
    background: {INFO_SOFT};
    border: 1px solid {INFO_BORDER};
    border-left: 3px solid {PRIMARY};
}}
QFrame#EvoSummaryBand[tone="ok"] {{
    background: {SUCCESS_SOFT};
    border: 1px solid {SUCCESS_BORDER};
    border-left: 3px solid {SUCCESS};
}}
QFrame#EvoSummaryBand[tone="error"] {{
    background: {DANGER_SOFT};
    border: 1px solid {DANGER_BORDER};
    border-left: 3px solid {DANGER};
}}
QFrame#EvoSummaryBand[tone="neutral"] {{
    background: {SURFACE_ALT};
    border: 1px solid {BORDER};
    border-left: 3px solid {BORDER_STRONG};
}}
QLabel#EvoSummaryHeadline {{
    color: {TEXT};
    font-size: 18px;
    font-weight: 700;
    background: transparent;
}}
QLabel#EvoSummaryReason {{
    color: {TEXT};
    font-size: 13px;
    background: transparent;
}}
QLabel#EvoSummaryNext {{
    color: {TEXT_MUTED};
    font-size: 12px;
    background: transparent;
}}
QFrame#EvoRiskNote {{
    background: {WARNING_SOFT};
    border: 1px solid {WARNING_BORDER};
    border-radius: 6px;
}}
QLabel#EvoRiskNoteText {{
    color: #92400E;
    font-size: 11px;
    background: transparent;
}}

QFrame#EvoMetricStrip {{
    background: {SURFACE_ALT};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QFrame#EvoMetricTile {{
    background: transparent;
    border: none;
}}
QFrame#EvoMetricTile[border_left="true"] {{
    border-left: 1px solid {BORDER};
}}
QFrame#EvoMetricTile[border_top="true"] {{
    border-top: 1px solid {BORDER};
}}
QLabel#EvoMetricLabel {{
    color: {TEXT_MUTED};
    font-size: 11px;
    font-weight: 600;
    background: transparent;
}}
QLabel#EvoMetricPrefix {{
    color: {TEXT_MUTED};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}
QLabel#EvoMetricValue {{
    color: {TEXT};
    font-size: 21px;
    font-weight: 700;
    background: transparent;
}}
QLabel#EvoMetricValue[tone="ok"] {{
    color: {SUCCESS};
}}
QLabel#EvoMetricValue[tone="error"] {{
    color: {DANGER};
}}
QLabel#EvoMetricValue[tone="warning"] {{
    color: {WARNING};
}}
QLabel#EvoMetricValue[tone="neutral"] {{
    color: {TEXT};
}}
QLabel#EvoMetricUnit {{
    color: {TEXT_MUTED};
    font-size: 11px;
    background: transparent;
}}
QLabel#EvoMetricCaption {{
    color: {TEXT_MUTED};
    font-size: 12px;
    background: transparent;
}}
QLabel#EvoMetricDetail {{
    color: {TEXT_SUBTLE};
    font-size: 11px;
    background: transparent;
}}
QFrame#EvoSignTest {{
    background: {SURFACE_ALT};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QComboBox#EvoFilter {{
    background: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER_STRONG};
    border-radius: 6px;
    padding: 4px 8px;
    min-height: 24px;
}}

QFrame#EvoProposalItem {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
}}
QFrame#EvoProposalItem:hover {{
    background: {SURFACE_ALT};
}}
QFrame#EvoProposalItem[selected="true"] {{
    background: {PRIMARY_SOFT};
    border: 1px solid {PRIMARY};
}}
QFrame#EvoAccent {{
    background: transparent;
    border: none;
    border-top-left-radius: 6px;
    border-bottom-left-radius: 6px;
}}
QFrame#EvoAccent[selected="true"] {{
    background: {PRIMARY};
}}
QListWidget#EvoProposalList {{
    background: transparent;
    border: none;
    outline: 0;
    padding: 0px;
}}
QListWidget#EvoProposalList::item {{
    background: transparent;
    border: none;
    padding: 0px;
    margin: 0px;
}}
QListWidget#EvoProposalList::item:selected {{
    background: transparent;
    color: {TEXT};
}}
QLabel#EvoProposalTitle {{
    color: {TEXT};
    font-size: 13px;
    font-weight: 600;
    background: transparent;
}}
QLabel#EvoProposalMeta {{
    color: {TEXT_MUTED};
    font-size: 11px;
    background: transparent;
}}
QLabel#EvoProposalTime {{
    color: {TEXT_SUBTLE};
    font-size: 10px;
    background: transparent;
}}
QLabel#EvoProposalId {{
    color: {TEXT_SUBTLE};
    font-family: "JetBrains Mono", "Cascadia Mono", Consolas, Menlo, monospace;
    font-size: 10px;
    background: transparent;
}}

QFrame#EvoEmptyPanel {{
    background: transparent;
    border: none;
}}
QLabel#EvoEmptyIcon {{
    color: {TEXT_SUBTLE};
    background: {SURFACE_MUTED};
    border: 1px solid {BORDER};
    border-radius: 18px;
    font-size: 16px;
    font-weight: 600;
}}
QLabel#EvoEmptyTitle {{
    color: {TEXT};
    font-size: 14px;
    font-weight: 600;
    background: transparent;
}}
QLabel#EvoEmptyHint {{
    color: {TEXT_MUTED};
    font-size: 12px;
    background: transparent;
}}
QProgressBar#EvoBusy {{
    background: {SURFACE_MUTED};
    border: none;
    border-radius: 2px;
    max-height: 4px;
    min-height: 4px;
}}
QProgressBar#EvoBusy::chunk {{
    background: {PRIMARY};
    border-radius: 2px;
}}

QTextBrowser#EvoDiffView {{
    background: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 8px;
    font-family: "JetBrains Mono", "Cascadia Mono", Consolas, Menlo, monospace;
    font-size: 11px;
    selection-background-color: {PRIMARY_SOFT};
}}
QTableWidget#EvoTable {{
    background: {SURFACE};
    alternate-background-color: #FBFCFE;
    border: none;
    gridline-color: {BORDER_LIGHT};
}}
QTableWidget#EvoTable::item {{
    padding: 5px 8px;
    border-bottom: 1px solid {BORDER_LIGHT};
}}
QTabWidget#EvoTabs::pane {{
    border: none;
    background: transparent;
}}

QFrame#EvoToast {{
    background: #1F2937;
    border-radius: 7px;
    border: 1px solid #374151;
}}
QLabel#EvoToastIcon {{
    color: #FFFFFF;
    font-size: 14px;
    font-weight: 700;
    background: transparent;
}}
QLabel#EvoToastText {{
    color: #F9FAFB;
    font-size: 12px;
    background: transparent;
}}

QFrame#CollapsibleSection {{
    background: transparent;
    border: none;
}}
QToolButton#CollapsibleHeader {{
    border: none;
    border-bottom: 1px solid {BORDER_LIGHT};
    border-radius: 0;
    background: transparent;
    padding: 5px 2px;
    color: {TEXT_MUTED};
    font-size: 12px;
    font-weight: 600;
    text-align: left;
}}
QToolButton#CollapsibleHeader:hover {{
    color: {PRIMARY_HOVER};
}}
QWidget#CollapsibleContent {{
    background: transparent;
    border: none;
}}

QMenu {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 18px 6px 12px;
    border-radius: 4px;
    color: {TEXT};
}}
QMenu::item:selected {{
    background: {PRIMARY_SOFT};
    color: {PRIMARY_HOVER};
}}
QMenu::item:disabled {{
    color: {TEXT_SUBTLE};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER};
    margin: 4px 6px;
}}
QToolTip {{
    background: #1F2937;
    color: #F9FAFB;
    border: 1px solid #374151;
    padding: 6px 8px;
    font-size: 11px;
}}
"""


def apply_theme(app: object) -> None:
    """应用浅色主题。

    Args:
        app: QApplication 实例。
    """

    app.setStyleSheet(build_qss())
