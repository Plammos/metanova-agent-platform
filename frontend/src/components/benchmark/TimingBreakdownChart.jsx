import { useMemo } from 'react';
import { AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer } from 'recharts';

export default function TimingBreakdownChart({ iterations }) {
    const data = useMemo(() => {
        if (!iterations?.length) return [];
        return iterations
            .filter(it => it.gen_time_s != null && it.score_time_s != null && it.duration_s > 0)
            .map(it => {
                const overhead = Math.max(0, it.duration_s - it.gen_time_s - it.score_time_s);
                return {
                    iter: it.iteration,
                    gen: +it.gen_time_s.toFixed(1),
                    score: +it.score_time_s.toFixed(1),
                    overhead: +overhead.toFixed(1),
                };
            });
    }, [iterations]);

    if (data.length < 3) return null;

    return (
        <div className="chart-card">
            <h3 className="card-title">Timing Breakdown</h3>
            <ResponsiveContainer width="100%" height={260}>
                <AreaChart data={data} margin={{ top: 5, right: 20, left: 0, bottom: 5 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                    <XAxis dataKey="iter" tick={{ fontSize: 11 }} stroke="var(--text-secondary)" />
                    <YAxis unit="s" tick={{ fontSize: 11 }} stroke="var(--text-secondary)" />
                    <Tooltip
                        contentStyle={{ background: 'var(--bg-secondary)', border: '1px solid var(--border)' }}
                        formatter={(val, name) => [`${val}s`, name === 'gen' ? 'Generation' : name === 'score' ? 'Scoring' : 'Overhead']}
                    />
                    <Legend formatter={(val) => val === 'gen' ? 'Generation' : val === 'score' ? 'Scoring' : 'Overhead'} />
                    <Area type="monotone" dataKey="gen" stackId="1" fill="var(--chart-blue, #4a90d9)" stroke="var(--chart-blue, #4a90d9)" fillOpacity={0.7} />
                    <Area type="monotone" dataKey="score" stackId="1" fill="var(--chart-red, #d94a4a)" stroke="var(--chart-red, #d94a4a)" fillOpacity={0.7} />
                    <Area type="monotone" dataKey="overhead" stackId="1" fill="var(--text-muted, #888)" stroke="var(--text-muted, #888)" fillOpacity={0.4} />
                </AreaChart>
            </ResponsiveContainer>
        </div>
    );
}
