import Keycloak from 'keycloak-js'

export const keycloak = new Keycloak({
  url: 'http://localhost:8180',
  realm: 'cohortops',
  clientId: 'cohortops-frontend',
})

let initialization: Promise<boolean> | null = null

export function initializeKeycloak() {
  if (!initialization) {
    initialization = keycloak.init({
      onLoad: 'login-required',
      flow: 'standard',
      pkceMethod: 'S256',
      checkLoginIframe: false,
    })
  }
  return initialization
}

export async function getFreshAccessToken(): Promise<string> {
  if (!keycloak.authenticated) {
    await keycloak.login()
    throw new Error('Please sign in to continue.')
  }

  try {
    await keycloak.updateToken(30)
  } catch {
    await keycloak.login()
    throw new Error('Your session needs authentication. Please sign in again.')
  }

  if (!keycloak.token) {
    throw new Error('No access token is available. Please sign in again.')
  }

  return keycloak.token
}

export function logoutKeycloak() {
  return keycloak.logout({
    redirectUri: window.location.origin,
  })
}

// Temporary P2 bootstrap access for the authenticated browser session.
if (typeof window !== 'undefined') {
  (window as Window & { __p2Keycloak?: typeof keycloak }).__p2Keycloak = keycloak;
}
