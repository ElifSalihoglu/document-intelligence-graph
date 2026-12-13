import { useState } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import { useBackendHealth } from '../api/useBackendHealth'
import { navItems } from '../navigation'
import { BackendStatus } from './BackendStatus'

export function AppLayout() {
  const [menuOpen, setMenuOpen] = useState(false)
  const { health, retry } = useBackendHealth()

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {menuOpen && (
        <div
          className="fixed inset-0 z-20 bg-slate-900/40 md:hidden"
          aria-hidden="true"
          onClick={() => setMenuOpen(false)}
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-30 w-60 border-r border-slate-200 bg-white p-4 transition-transform md:translate-x-0 ${
          menuOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="mb-6 px-2 text-sm font-semibold text-indigo-600">Document Intelligence Graph</div>
        <nav aria-label="Main">
          <ul className="space-y-1">
            {navItems.map(({ path, label }) => (
              <li key={path}>
                <NavLink
                  to={path}
                  end={path === '/'}
                  onClick={() => setMenuOpen(false)}
                  className={({ isActive }) =>
                    `block rounded-md px-3 py-2 text-sm font-medium ${
                      isActive ? 'bg-indigo-50 text-indigo-700' : 'text-slate-600 hover:bg-slate-100'
                    }`
                  }
                >
                  {label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
      </aside>

      <div className="md:pl-60">
        <header className="sticky top-0 z-10 flex h-14 items-center justify-between border-b border-slate-200 bg-white px-4">
          <button
            type="button"
            className="rounded-md p-2 text-slate-600 hover:bg-slate-100 md:hidden"
            aria-label="Open navigation"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((open) => !open)}
          >
            ☰
          </button>
          <div className="ml-auto">
            <BackendStatus health={health} onRetry={retry} />
          </div>
        </header>
        <main className="p-6">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
