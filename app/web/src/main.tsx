import { createRoot } from 'react-dom/client'
import './styles.css'
import App from './App'
// after every other stylesheet (the screens' own come with App): the compact layout overrides them below 1200 px
import './compact.css'

createRoot(document.getElementById('root')!).render(<App />)
