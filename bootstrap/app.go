package bootstrap

import _ "embed"

//go:embed app-access.sql
var AppAccess string

//go:embed app-runtime-grants.sql
var AppRuntimeGrants string
