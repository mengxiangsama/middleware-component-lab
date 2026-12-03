package io.github.middlewarelab.gremlin;

import org.apache.tinkerpop.gremlin.process.traversal.dsl.graph.GraphTraversalSource;
import org.apache.tinkerpop.gremlin.structure.T;
import org.apache.tinkerpop.gremlin.structure.Vertex;
import org.apache.tinkerpop.gremlin.tinkergraph.structure.TinkerGraph;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Set;

import static io.github.middlewarelab.gremlin.WarehouseLanes.findEnabledRoutes;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class WarehouseLanesTest {
    @Test
    void findsOnlyEnabledDirectedRoutesOfAtMostTwoLanes() throws Exception {
        try (TinkerGraph graph = TinkerGraph.open(); GraphTraversalSource traversal = graph.traversal()) {
            seed(graph);
            List<List<String>> openRoutes = findEnabledRoutes(traversal, "WH-EAST", "STORE-OPEN");

            assertEquals(2, openRoutes.size());
            assertEquals(Set.of(
                    List.of("WH-EAST", "STORE-OPEN"),
                    List.of("WH-EAST", "HUB-NORTH", "STORE-OPEN")
            ), Set.copyOf(openRoutes));
            System.out.println("STORE-OPEN routes: " + openRoutes);

            List<List<String>> blockedRoutes = findEnabledRoutes(traversal, "WH-EAST", "STORE-BLOCKED");
            assertTrue(blockedRoutes.isEmpty(), "disabled lane must not be traversed");
            System.out.println("STORE-BLOCKED routes: " + blockedRoutes);

            List<List<String>> reversedRoutes = findEnabledRoutes(traversal, "STORE-OPEN", "WH-EAST");
            assertTrue(reversedRoutes.isEmpty(), "outgoing lanes must not be traversed backwards");
            System.out.println("Reversed routes: " + reversedRoutes);

            List<List<String>> distantRoutes = findEnabledRoutes(traversal, "WH-EAST", "STORE-FAR");
            assertTrue(distantRoutes.isEmpty(), "the available path to STORE-FAR takes three hops");
            System.out.println("STORE-FAR within two hops: " + distantRoutes);
        }
    }

    private void seed(TinkerGraph graph) {
        Vertex warehouse = graph.addVertex(T.id, "WH-EAST", T.label, "warehouse");
        Vertex north = graph.addVertex(T.id, "HUB-NORTH", T.label, "hub");
        Vertex transfer = graph.addVertex(T.id, "HUB-TRANSFER", T.label, "hub");
        Vertex open = graph.addVertex(T.id, "STORE-OPEN", T.label, "store");
        Vertex blocked = graph.addVertex(T.id, "STORE-BLOCKED", T.label, "store");
        Vertex distant = graph.addVertex(T.id, "STORE-FAR", T.label, "store");

        warehouse.addEdge("lane", open, "enabled", true);
        warehouse.addEdge("lane", north, "enabled", true);
        north.addEdge("lane", open, "enabled", true);
        north.addEdge("lane", blocked, "enabled", false);
        north.addEdge("lane", transfer, "enabled", true);
        transfer.addEdge("lane", distant, "enabled", true);
    }
}
