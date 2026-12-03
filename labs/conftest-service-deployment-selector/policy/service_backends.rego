package main

deny contains message if {
    some entry in input
    service := entry.contents
    service.kind == "Service"
    object.get(service, ["spec", "type"], "ClusterIP") != "ExternalName"

    selector := object.get(service, ["spec", "selector"], {})
    count(selector) > 0
    service_namespace := namespace_of(service)
    not matching_deployment(service_namespace, selector)

    message := sprintf(
        "Service %s/%s has no matching Deployment pod template",
        [service_namespace, service.metadata.name],
    )
}

namespace_of(resource) := object.get(resource, ["metadata", "namespace"], "default")

matching_deployment(namespace, selector) if {
    some entry in input
    deployment := entry.contents
    deployment.kind == "Deployment"
    namespace_of(deployment) == namespace

    labels := object.get(deployment, ["spec", "template", "metadata", "labels"], {})
    every key, value in selector {
        labels[key] == value
    }
}
