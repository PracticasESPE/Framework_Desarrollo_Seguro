import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { PrimeReactProvider } from 'primereact/api'
import App from './App'
import 'primereact/resources/themes/lara-light-indigo/theme.css'
import 'primereact/resources/primereact.min.css'
import 'primeicons/primeicons.css'
import 'primeflex/primeflex.css'
import './sakai/layout/layout.scss'
import './estilos.css'
import './sakai/adaptaciones.css'

const raiz = document.getElementById('root')
if (raiz === null) throw new Error('Falta el elemento #root en index.html')

const nonce = document.querySelector<HTMLMetaElement>('meta[name="estilos-nonce"]')?.content

createRoot(raiz).render(
  <StrictMode>
    <PrimeReactProvider value={{ nonce }}>
      <App />
    </PrimeReactProvider>
  </StrictMode>,
)
