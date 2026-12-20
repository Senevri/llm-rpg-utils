import sys
sys.path.insert(0, ".")
from lib.windows_automation import UiaTree, UiaNode

class Info:
    def __init__(self, ct, name):
        self.control_type, self.name = ct, name
        self.automation_id, self.class_name = "", ""
        self.enabled, self.offscreen = True, False

class R:
    left, top, right, bottom = 0, 0, 10, 10

class W:
    def __init__(self, ct, name, kids=()):
        self.element_info = Info(ct, name)
        self._kids = list(kids)
    def children(self):
        return self._kids
    def rectangle(self):
        return R()

doc = W("Document", "page", [
    W("List", "items", [
        W("ListItem", "row 1", [W("Text", "hello")]),
        W("ListItem", "row 2", [W("Text", "world")]),
    ]),
    W("Button", "OK"),
])
tree = UiaTree.build(doc)
nodes = list(tree.walk())
assert len(nodes) == 7, len(nodes)
assert tree.root.depth == 0
texts = list(tree.iter_control("text"))
assert [t.name for t in texts] == ["hello", "world"]
assert texts[0].path() == ("Document", "List", "ListItem", "Text")
hits = tree.find(control_type="Text", name="hello")
assert len(hits) == 1 and hits[0] is texts[0]
assert tree.find_one(control_type="Button") is not None
vis = tree.to_html()
assert "<ul><li" in vis and "Document" in vis
d = tree.dump()
assert "Text" in d and "<List>" in d
print(d)
print("SMOKE OK")