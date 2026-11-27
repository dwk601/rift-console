package bootstrap

import _ "embed"

//go:embed app-access.sql
var appLocalAccess string

//go:embed app-dataset-grants.sql
var appDatasetGrants string

var AppAccess = appLocalAccess + "\n" + appDatasetGrants

//go:embed app-runtime-grants.sql
var AppRuntimeGrants string
