"""PyQt6 样式表 — 现代暗色主题"""

MAIN_STYLE = """
QMainWindow {
    background-color: #1a1a2e;
}

QWidget#centralWidget {
    background-color: #1a1a2e;
}

QLabel {
    color: #e0e0e0;
    font-size: 13px;
}

QLabel#titleLabel {
    font-size: 22px;
    font-weight: bold;
    color: #ffffff;
    padding: 8px 0;
}

QLabel#statusLabel {
    font-size: 12px;
    color: #a0a0b0;
    padding: 4px 8px;
    background-color: #16213e;
    border-radius: 6px;
}

QLabel#sectionLabel {
    font-size: 14px;
    font-weight: bold;
    color: #c0c0d0;
    padding: 4px 0;
}

QListWidget {
    background-color: #16213e;
    border: 1px solid #2a2a4a;
    border-radius: 8px;
    padding: 4px;
    color: #e0e0e0;
    font-size: 13px;
    outline: none;
}

QListWidget::item {
    padding: 10px 12px;
    border-radius: 6px;
    margin: 2px 0;
}

QListWidget::item:selected {
    background-color: #0f3460;
    color: #ffffff;
}

QListWidget::item:hover {
    background-color: #1a1a3e;
}

QPushButton {
    background-color: #0f3460;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 10px 20px;
    font-size: 13px;
    font-weight: bold;
    min-height: 20px;
}

QPushButton:hover {
    background-color: #1a4a7a;
}

QPushButton:pressed {
    background-color: #0a2540;
}

QPushButton:disabled {
    background-color: #2a2a4a;
    color: #606080;
}

QPushButton#castButton {
    background-color: #e94560;
    font-size: 16px;
    padding: 14px 32px;
    border-radius: 12px;
    min-height: 28px;
}

QPushButton#castButton:hover {
    background-color: #ff5a75;
}

QPushButton#castButton:pressed {
    background-color: #c03050;
}

QPushButton#castButton:disabled {
    background-color: #4a2030;
    color: #806070;
}

QPushButton#stopButton {
    background-color: #533483;
    font-size: 16px;
    padding: 14px 32px;
    border-radius: 12px;
    min-height: 28px;
}

QPushButton#stopButton:hover {
    background-color: #6a45a0;
}

QPushButton#refreshButton {
    background-color: transparent;
    border: 1px solid #2a2a4a;
    color: #a0a0c0;
    padding: 8px 16px;
    font-size: 12px;
    font-weight: normal;
}

QPushButton#refreshButton:hover {
    background-color: #16213e;
    border-color: #3a3a5a;
}

QRadioButton {
    color: #c0c0d0;
    font-size: 13px;
    spacing: 8px;
}

QRadioButton::indicator {
    width: 16px;
    height: 16px;
}

QComboBox {
    background-color: #16213e;
    color: #e0e0e0;
    border: 1px solid #2a2a4a;
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 13px;
    min-width: 100px;
}

QComboBox:hover {
    border-color: #3a3a5a;
}

QComboBox::drop-down {
    border: none;
    width: 24px;
}

QComboBox QAbstractItemView {
    background-color: #16213e;
    color: #e0e0e0;
    border: 1px solid #2a2a4a;
    selection-background-color: #0f3460;
}

QGroupBox {
    background-color: #16213e;
    border: 1px solid #2a2a4a;
    border-radius: 8px;
    margin-top: 16px;
    padding-top: 20px;
    font-size: 13px;
    color: #c0c0d0;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}

QScrollBar:vertical {
    background-color: #1a1a2e;
    width: 8px;
    border-radius: 4px;
}

QScrollBar::handle:vertical {
    background-color: #2a2a4a;
    border-radius: 4px;
    min-height: 20px;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}

QCheckBox {
    color: #c0c0d0;
    font-size: 13px;
    spacing: 8px;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #2a2a4a;
    border-radius: 3px;
    background-color: #16213e;
}

QCheckBox::indicator:checked {
    background-color: #e94560;
    border-color: #e94560;
}

QCheckBox::indicator:hover {
    border-color: #3a3a5a;
}

QLabel#dropHintLabel {
    color: #606080;
    font-size: 11px;
    padding: 8px 12px;
    border: 1px dashed #2a2a4a;
    border-radius: 6px;
    background-color: #12122a;
}
"""
