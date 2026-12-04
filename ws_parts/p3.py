    def ancestors(self):
        """Parents up to the root, nearest first."""
        chain = []
        node = self.parent
        while node is not None:
            chain.append(node)
            node = node.parent
        return chain

    def path(self):
        """Control types from the root down to this node."""
        return tuple(n.control_type for n in reversed([self] + self.ancestors()))

    def click(