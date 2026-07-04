from __future__ import annotations

from ..models.tool import ToolDefinition, ToolGroupDefinition

TOOLS: tuple[ToolDefinition, ...] = (
    ToolDefinition("move", "Переміщення", "V", "selection"),
    ToolDefinition("rect_select", "Прямокутне виділення", "M", "selection"),
    ToolDefinition("lasso", "Ласо", "L", "selection"),
    ToolDefinition("magnetic_lasso", "Магнітне ласо", "Shift+L", "selection"),
    ToolDefinition("quick_select", "Швидке виділення", "W", "selection"),
    ToolDefinition("crop", "Обрізання", "C", "selection"),
    ToolDefinition("eyedropper", "Піпетка", "I", "selection"),
    ToolDefinition("patch", "Заплатка", "P", "retouch"),
    ToolDefinition("healing_brush", "Відновлення", "J", "retouch"),
    ToolDefinition("spot_healing", "Точкове відновлення", "Shift+J", "retouch"),
    ToolDefinition("brush", "Пензель", "B", "retouch"),
    ToolDefinition("clone_stamp", "Штамп", "S", "retouch"),
    ToolDefinition("history_brush", "Історичний пензель", "Y", "retouch"),
    ToolDefinition("eraser", "Гумка", "E", "retouch"),
    ToolDefinition("gradient", "Градієнт", "G", "retouch"),
    ToolDefinition("fill", "Заливка", "K", "retouch"),
    ToolDefinition("blur", "Розмиття", "R", "retouch"),
    ToolDefinition("sharpen", "Різкість", "Shift+R", "retouch"),
    ToolDefinition("text_horizontal", "Горизонтальний текст", None, "type"),
    ToolDefinition("text_vertical", "Вертикальний текст", None, "type"),
    ToolDefinition("text_mask_horizontal", "Горизонтальна текстова маска", None, "type"),
    ToolDefinition("text_mask_vertical", "Вертикальна текстова маска", None, "type"),
    ToolDefinition("path_select", "Вибір контуру", "A", "type"),
    ToolDefinition("shape_rect", "Прямокутник", None, "type"),
    ToolDefinition("shape_ellipse", "Еліпс", None, "type"),
    ToolDefinition("shape_line", "Пряма", None, "type"),
    ToolDefinition("shape_more", "Інше", None, "type"),
    ToolDefinition("hand", "Рука", "H", "navigation"),
)

TOOL_GROUPS: tuple[ToolGroupDefinition, ...] = (
    ToolGroupDefinition("move", ("move",)),
    ToolGroupDefinition("selection", ("rect_select", "lasso", "magnetic_lasso", "quick_select")),
    ToolGroupDefinition("crop", ("crop",)),
    ToolGroupDefinition("eyedropper", ("eyedropper",)),
    ToolGroupDefinition("healing", ("patch", "healing_brush", "spot_healing", "clone_stamp")),
    ToolGroupDefinition("brush", ("brush", "history_brush")),
    ToolGroupDefinition("eraser", ("eraser",)),
    ToolGroupDefinition("gradient", ("gradient", "fill")),
    ToolGroupDefinition("focus", ("blur", "sharpen")),
    ToolGroupDefinition(
        "text",
        ("text_horizontal", "text_vertical", "text_mask_horizontal", "text_mask_vertical"),
        shortcut="T",
    ),
    ToolGroupDefinition("path", ("path_select",)),
    ToolGroupDefinition(
        "shape",
        ("shape_rect", "shape_ellipse", "shape_line", "shape_more"),
        shortcut="U",
    ),
    ToolGroupDefinition("hand", ("hand",), pin_to_bottom=True),
)

DEFAULT_TOOL_ID = "hand"
