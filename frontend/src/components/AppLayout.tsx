import { useEffect, useState } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import { useBackendHealth } from '../api/useBackendHealth'
import { developerItems, navItems } from '../navigation'
import { BackendStatus } from './BackendStatus'

const linkClass = ({ isActive }: { isActive: boolean }) =>
  `block border-l-2 py-1.5 pl-3 text-sm ${
    isActive
      ? 'border-clay font-semibold text-ink'
      : 'border-transparent text-muted hover:border-rule hover:text-ink'
  }`

export function AppLayout() {
  const [menuOpen, setMenuOpen] = useState(false)
  const { health, retry } = useBackendHealth()

  useEffect(() => {
    if (!menuOpen) return
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && setMenuOpen(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [menuOpen])

  return (
    <div className="min-h-screen bg-paper text-ink">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-ink focus:px-3 focus:py-2 focus:text-paper"
      >
        Skip to content
      </a>

      {menuOpen && (
        <div
          className="fixed inset-0 z-20 bg-ink/40 md:hidden"
          aria-hidden="true"
          onClick={() => setMenuOpen(false)}
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-30 flex w-64 flex-col border-r border-rule bg-paper px-5 py-6 transition-transform md:translate-x-0 ${
          menuOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="mb-8">
          <p className="font-serif text-xl leading-tight font-semibold text-ink">Document Intelligence</p>
          <p className="mt-1 text-xs text-muted">Read, check, and trust what is on the page.</p>
        </div>
        <nav aria-label="Main" className="flex-1 overflow-y-auto">
          <ul className="space-y-0.5">
            {navItems.map(({ path, label }) => (
              <li key={path}>
                <NavLink to={path} end={path === '/'} onClick={() => setMenuOpen(false)} className={linkClass}>
                  {label}
                </NavLink>
              </li>
            ))}
          </ul>
          <p className="mt-8 mb-1 border-t border-rule pt-4 text-xs font-medium tracking-widest text-muted uppercase">
            Developer Tools
          </p>
          <ul className="space-y-0.5">
            {developerItems.map(({ path, label }) => (
              <li key={path}>
                <NavLink to={path} onClick={() => setMenuOpen(false)} className={linkClass}>
                  {label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
      </aside>

      <div className="md:pl-64">
        <header className="sticky top-0 z-10 flex h-14 items-center justify-between border-b border-rule bg-paper px-4 sm:px-8">
          <button
            type="button"
            className="-ml-2 rounded-md p-2 text-ink hover:bg-paper-deep md:hidden"
            aria-label="Open navigation"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((open) => !open)}
          >
            <span aria-hidden="true" className="text-lg leading-none">
              ☰
            </span>
          </button>
          <span className="ml-3 font-serif text-base font-semibold md:hidden">Document Intelligence</span>
          <div className="ml-auto">
            <BackendStatus health={health} onRetry={retry} />
          </div>
        </header>
        <main id="main" tabIndex={-1} className="mx-auto max-w-6xl px-4 py-8 sm:px-8 sm:py-10">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
