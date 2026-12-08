import { useState, useEffect } from 'react';
import { NavLink } from 'react-router-dom';
import {
    Zap, RefreshCw, Monitor,
    FlaskConical, Dna, ShieldCheck
} from 'lucide-react';
import { api } from '../api/client';

const NAV_SECTIONS = [
    {
        label: 'Data',
        links: [
            { to: '/', icon: Zap, label: 'Dashboard' },
            { to: '/epochs', icon: RefreshCw, label: 'Epochs' },
        ],
    },
    {
        label: 'Operations',
        links: [
            { to: '/instances', icon: Monitor, label: 'Instances', badgeKey: 'instances' },
            { to: '/benchmarks', icon: FlaskConical, label: 'Benchmarks', badgeKey: 'running' },
            { to: '/miner-lab', icon: Dna, label: 'Miner Lab' },
        ],
    },
    {
        label: 'System',
        links: [
            { to: '/governance', icon: ShieldCheck, label: 'Governance' },
        ],
    },
];

function useSidebarCounts() {
    const [counts, setCounts] = useState({ instances: 0, running: 0 });

    useEffect(() => {
        let mounted = true;

        async function fetch() {
            try {
                const [instData, scoreData] = await Promise.allSettled([
                    api.instances.list(),
                    api.scores.summary(),
                ]);

                if (!mounted) return;

                const instances = instData.status === 'fulfilled'
                    ? (instData.value?.instances?.filter(i =>
                        ['active', 'ready'].includes(i.status?.toLowerCase())
                    )?.length ?? 0)
                    : 0;

                const running = scoreData.status === 'fulfilled'
                    ? (scoreData.value?.runs?.filter(r =>
                        ['running', 'queued'].includes(r.status?.toLowerCase())
                    )?.length ?? 0)
                    : 0;

                setCounts({ instances, running });
            } catch {
                // silent — sidebar badges are non-critical
            }
        }

        fetch();
        const interval = setInterval(fetch, 30000);
        return () => { mounted = false; clearInterval(interval); };
    }, []);

    return counts;
}

export default function Sidebar() {
    const counts = useSidebarCounts();

    return (
        <aside className="sidebar">
            <div className="sidebar-brand">
                <div className="sidebar-brand-icon">M</div>
                <div className="sidebar-brand-text">
                    Meta<span>Nova</span>
                </div>
            </div>

            {NAV_SECTIONS.map((section) => (
                <div className="sidebar-section" key={section.label}>
                    <div className="sidebar-section-label">{section.label}</div>
                    {section.links.map((link) => {
                        const Icon = link.icon;
                        const count = link.badgeKey ? counts[link.badgeKey] : 0;
                        return (
                            <NavLink
                                key={link.to}
                                to={link.to}
                                className={({ isActive }) =>
                                    `sidebar-link ${isActive ? 'active' : ''}`
                                }
                                end={link.to === '/'}
                            >
                                <Icon size={16} className="sidebar-link-icon" />
                                {link.label}
                                {count > 0 && (
                                    <span className="sidebar-badge">{count}</span>
                                )}
                            </NavLink>
                        );
                    })}
                </div>
            ))}

            <div style={{ marginTop: 'auto', padding: '0 var(--space-5)' }}>
                <div className="sidebar-footer-text">
                    SN68 &bull; v1.0.0
                </div>
            </div>
        </aside>
    );
}
