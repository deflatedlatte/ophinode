from typing import cast

from ophinode.exceptions.site import (
    DependencyCycleError,
    UnknownDependencyGroupError,
)

class DependencyManager:
    """Order named nodes so that each node comes after its dependencies.

    Each node can hold several values (e.g. all pages of a dependency
    group). A node becomes ready when every node it depends on has been
    fulfilled. Ready nodes are kept in the order they became ready, so
    the resulting order is deterministic.

    A DependencyManager is meant to be used once: build the graph with
    add_node() and add_dependency(), then repeatedly take a ready node
    and fulfill it.
    """

    def __init__(self):
        self._nodes = {}
        self._ready_nodes = {}
        self._fulfilled_nodes = {}

    def add_node(self, name, value):
        if name in self._nodes:
            node = self._nodes[name]
            if node._is_fulfilled:
                raise ValueError("cannot add a value to a node that is already fulfilled")
            node._values.append(value)
            return node
        node = DependencyNode(name, value)
        self._nodes[name] = node
        self._ready_nodes[name] = node    # new node is ready by default, because it has no dependency yet
        return node

    def add_dependency(self, source_name, target_name):
        """Make source_name depend on target_name."""
        if source_name not in self._nodes:
            raise UnknownDependencyGroupError(
                "unknown dependency group: '{}'".format(source_name)
            )
        if target_name not in self._nodes:
            raise UnknownDependencyGroupError(
                "unknown dependency group: '{}'".format(target_name)
            )
        source = self._nodes[source_name]
        target = self._nodes[target_name]
        if source._is_fulfilled:
            raise ValueError("cannot add a dependency to a node that is already fulfilled")
        source._depends_on.append(target)
        target._required_by.append(source)
        if target._is_fulfilled:
            # an edge to a fulfilled node is satisfied right away
            source._fulfilled_dependencies += 1
        else:
            self._ready_nodes.pop(source_name, None)

    def fulfill_node(self, name):
        if name not in self._ready_nodes:
            raise ValueError(
                "cannot fulfill node '{}' because it is not ready".format(name)
            )
        node = self._nodes[name]
        node._is_fulfilled = True
        self._ready_nodes.pop(name)
        self._fulfilled_nodes[name] = node
        for i in node._required_by:
            i._fulfilled_dependencies += 1
            if len(i._depends_on) == i._fulfilled_dependencies:
                self._ready_nodes[i._name] = i

    def next_ready_node(self):
        """Return the ready node that became ready first, or None."""
        for node in self._ready_nodes.values():
            return node
        return None

    @property
    def ready_nodes(self):
        return self._ready_nodes

    @property
    def is_finished(self):
        return len(self._fulfilled_nodes) == len(self._nodes)

    def find_cycle(self):
        """Return a list of node names forming a cycle, or None.

        Once no node is ready, every unfulfilled node depends on at
        least one other unfulfilled node, so following such
        dependencies always ends up in a cycle.
        """
        if self._ready_nodes or self.is_finished:
            return None
        start = next(
            n for n in self._nodes.values() if not n._is_fulfilled
        )
        path: list = []
        position = {}
        node = start
        while node._name not in position:
            position[node._name] = len(path)
            path.append(node._name)
            node = next(d for d in node._depends_on if not d._is_fulfilled)
        cycle = path[position[node._name]:]
        cycle.append(node._name)
        return cycle

    def resolve_order(self) -> list:
        """Fulfill every node and return their values in dependency order.

        Raises DependencyCycleError if the dependencies form a cycle.
        """
        order = []
        while True:
            node = self.next_ready_node()
            if node is None:
                break
            order.extend(node._values)
            self.fulfill_node(node._name)
        if not self.is_finished:
            # no node is ready, but some are not fulfilled, so find_cycle()
            # finds a cycle rather than returning None
            cycle = cast(list, self.find_cycle())
            raise DependencyCycleError(
                "dependency groups form a cycle: {}".format(
                    " -> ".join(repr(n) for n in cycle)
                )
            )
        return order

class DependencyNode:
    def __init__(self, name, value):
        self._name = name
        self._values = [value]
        self._is_fulfilled = False
        self._depends_on = []
        self._required_by = []
        self._fulfilled_dependencies = 0
