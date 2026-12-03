#DeploymentValues: {
	replicas:                 int & >=1
	poolMaxPerReplica:        int & >=1
	databaseConnectionBudget: int & >=1
	plannedConnections:       replicas * poolMaxPerReplica
	plannedConnections:       <=databaseConnectionBudget
	...
}

#DeploymentValues
