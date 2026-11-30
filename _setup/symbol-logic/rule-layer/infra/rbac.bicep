// Grants the MCP identity Storage Blob Data Reader on the baseline and rule-layer containers only.
// Scoped to containers, not the account, so the identity cannot read other containers or write anywhere.
targetScope = 'resourceGroup'

param storageAccountName string
param principalId string

var storageBlobDataReader = '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1'

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: storageAccountName
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' existing = {
  parent: storage
  name: 'default'
}

resource memory 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' existing = {
  parent: blobService
  name: 'memory'
}

resource ruleLayer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' existing = {
  parent: blobService
  name: 'rule-layer'
}

resource memoryReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(memory.id, principalId, storageBlobDataReader)
  scope: memory
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobDataReader)
    principalId: principalId
    principalType: 'ServicePrincipal'
  }
}

resource ruleLayerReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(ruleLayer.id, principalId, storageBlobDataReader)
  scope: ruleLayer
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobDataReader)
    principalId: principalId
    principalType: 'ServicePrincipal'
  }
}
