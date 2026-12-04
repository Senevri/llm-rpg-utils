

class UiaNode:
    """Snapshot of one UIA element plus its position in the tree.

    UIA properties are read once, at build time, so the tree can be
    walked repeatedly without round-trips into the UIAutomation API.
    The pywinauto UIAWrapper is kept on ``.element`` for actions.
    """

    def __init__(self, element, control_type="", name="", automation_id="",
                 class_name="", rectangle=None, enabled=True, visible=True):
        self.element = element
        self.control_type = control_type
        self.name = name
        self.automation_id = automation_id
        self.class_name = class_name
        self.rectangle = rectangle
        self.enabled = enabled
        self.visible = visible
        self.children: List["UiaNode"] = []
        self.parent: Optional["UiaNode"] = None
        self.depth: int = 0

    @classmethod
    def from_wrapper(cls, wrapper) -> "UiaNode":
        """Snapshot a pywinauto UIAWrapper (or UIAElementInfo)."""
        info = getattr(wrapper, "element_info", wrapper)
        return cls(
            element=wrapper,
            control_type=_get(info, "control_type", ""),
            name=_get(info, "name", ""),
            automation_id=_get(info, "automation_id", ""),
            class_name=_get(info, "class_name", ""),
            rectangle=_rect(wrapper),
            enabled=_get(info, "enabled", True),
            visible=not _get(info, "offscreen", False),
        )

    @property
    def is_leaf(self) -> bool:
        return not self.children

    @property
    def text(self) -> str:
        return self.name or ""
#@@