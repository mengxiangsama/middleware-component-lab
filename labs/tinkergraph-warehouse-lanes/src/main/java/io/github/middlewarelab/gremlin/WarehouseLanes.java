package io.github.middlewarelab.gremlin;

import org.apache.tinkerpop.gremlin.process.traversal.dsl.graph.GraphTraversalSource;
import org.apache.tinkerpop.gremlin.process.traversal.dsl.graph.__;
import org.apache.tinkerpop.gremlin.structure.Vertex;

import java.util.List;

public final class WarehouseLanes {
    private static final int MAX_HOPS = 2;

    private WarehouseLanes() {
    }

    public static List<List<String>> findEnabledRoutes(GraphTraversalSource graph, String origin, String destination) {
        return graph.V(origin)
                .repeat(__.outE("lane").has("enabled", true).inV().simplePath())
                .emit(__.hasId(destination))
                .times(MAX_HOPS)
                .hasId(destination)
                .path()
                .map(traverser -> traverser.get().objects().stream()
                        .filter(Vertex.class::isInstance)
                        .map(Vertex.class::cast)
                        .map(vertex -> vertex.id().toString())
                        .toList())
                .toList();
    }
}
