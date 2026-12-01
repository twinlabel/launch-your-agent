// Dev deployment of the read-only Regulations MCP server.
// Deploy to resource group rg-regulations-mcp-dev in swedencentral. See README in this folder for the commands.
targetScope = 'resourceGroup'

@description('Azure region. Must stay in the EU.')
@allowed(['swedencentral', 'westeurope', 'northeurope'])
param location string = 'swedencentral'

@description('Name prefix for dev resources.')
param prefix string = 'regmcp-dev'

@description('Resource group of the regulatory watch that owns the baseline and rule-layer storage.')
param watchResourceGroup string = 'rg-twinlabel-regulatory-watch'

@description('Storage account holding the baseline (memory) and rule-layer containers.')
param watchStorageAccount string = 'sttlregwatch1d5d78'

@description('Entra application (client) ID protecting the MCP endpoint.')
param entraClientId string

@description('Tenant ID for Entra authentication.')
param tenantId string = tenant().tenantId

@description('Container image. Use the placeholder for the first deploy, then the image built into ACR.')
param image string = 'mcr.microsoft.com/k8se/quickstart:latest'

@description('Container port the MCP server listens on.')
param targetPort int = 8080

var suffix = uniqueString(resourceGroup().id)
var acrName = take('acr${replace(prefix, '-', '')}${suffix}', 50)
var identityName = 'id-${prefix}'
var lawName = 'law-${prefix}'
var envName = 'cae-${prefix}'
var appName = 'ca-${prefix}'
var storageHost = 'https://${watchStorageAccount}.blob.${environment().suffixes.storage}'

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: identityName
  location: location
}

resource acr 'Microsoft.ContainerRegistry/registries@2023-11-01-preview' = {
  name: acrName
  location: location
  sku: { name: 'Basic' }
  properties: {
    adminUserEnabled: false
    publicNetworkAccess: 'Enabled'
  }
}

// AcrPull lets Container Apps pull the image with the managed identity, without credentials.
resource acrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(acr.id, identity.id, 'AcrPull')
  scope: acr
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

// Read-only access to the two containers the MCP reads, scoped to the containers rather than the account.
module blobReaders 'rbac.bicep' = {
  name: 'blob-readers'
  scope: resourceGroup(watchResourceGroup)
  params: {
    storageAccountName: watchStorageAccount
    principalId: identity.properties.principalId
  }
}

resource law 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: lawName
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: envName
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: law.properties.customerId
        sharedKey: law.listKeys().primarySharedKey
      }
    }
  }
}

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: appName
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${identity.id}': {}
    }
  }
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: targetPort
        transport: 'auto'
        allowInsecure: false
      }
      registries: [
        {
          server: acr.properties.loginServer
          identity: identity.id
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'regulations-mcp'
          image: image
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
          env: [
            { name: 'REG_STORAGE_ACCOUNT_URL', value: storageHost }
            { name: 'REG_BASELINE_CONTAINER', value: 'memory' }
            { name: 'REG_RULE_CONTAINER', value: 'rule-layer' }
            { name: 'ENVIRONMENT', value: 'dev' }
            { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }
            { name: 'PORT', value: string(targetPort) }
          ]
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 1
      }
    }
  }
  dependsOn: [
    acrPull
    blobReaders
  ]
}

// Entra sign-in is required. Unauthenticated requests get 401, so there is no anonymous access.
resource auth 'Microsoft.App/containerApps/authConfigs@2024-03-01' = {
  parent: app
  name: 'current'
  properties: {
    platform: { enabled: true }
    globalValidation: {
      unauthenticatedClientAction: 'Return401'
    }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          openIdIssuer: '${environment().authentication.loginEndpoint}${tenantId}/v2.0'
          clientId: entraClientId
        }
        validation: {
          allowedAudiences: [
            'api://${entraClientId}'
          ]
        }
      }
    }
    login: {
      tokenStore: { enabled: false }
    }
  }
}

output appUrl string = 'https://${app.properties.configuration.ingress.fqdn}/mcp'
output acrLoginServer string = acr.properties.loginServer
output identityPrincipalId string = identity.properties.principalId
