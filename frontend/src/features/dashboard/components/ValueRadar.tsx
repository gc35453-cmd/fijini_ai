import React, { useMemo } from "react";
import {
  ScatterChart,
  Scatter,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  ZAxis,
  Cell,
} from "recharts";
import { PapertradeBetRow } from "../../../api/papertrade";

interface ValueRadarProps {
  opportunities: PapertradeBetRow[];
  className?: string;
}

export const ValueRadar: React.FC<ValueRadarProps> = ({ opportunities, className = "" }) => {
  const data = useMemo(() => {
    return opportunities.map((opp) => {
      const impliedProb = 1 / opp.odd_exec;
      const modelProb = opp.fair_odds ? 1 / opp.fair_odds : 0;
      const edge = opp.edge || 0;
      const size = opp.stake || 1;

      return {
        id: opp.id,
        partido: `${opp.home_team} vs ${opp.away_team}`,
        mercado: opp.market_name,
        pick: opp.selection,
        cuota: opp.odd_exec,
        impliedProb: Number((impliedProb * 100).toFixed(1)),
        modelProb: Number((modelProb * 100).toFixed(1)),
        edge: Number((edge * 100).toFixed(1)),
        size: size,
      };
    }).filter((d) => d.edge > 0);
  }, [opportunities]);

  const CustomTooltip = ({ active, payload }: any) => {
    if (active && payload && payload.length) {
      const point = payload[0].payload;
      return (
        <div className="panel-base min-w-[210px] rounded-lg p-3">
          <p className="mb-1 text-sm font-semibold text-white">{point.partido}</p>
          <div className="mb-2 flex items-center justify-between text-xs text-white/70">
            <span>{point.mercado}</span>
            <span className="font-medium text-emerald-400">{point.pick}</span>
          </div>

          <div className="mt-3 space-y-1.5 border-t border-white/10 pt-3">
            <div className="flex justify-between text-xs">
              <span className="text-white/60">Mercado ({point.cuota.toFixed(2)})</span>
              <span className="font-medium text-white">{point.impliedProb}%</span>
            </div>
            <div className="flex justify-between text-xs">
              <span className="text-white/60">Modelo (Avenor)</span>
              <span className="font-medium text-primary">{point.modelProb}%</span>
            </div>
            <div className="flex justify-between text-xs pt-1">
              <span className="text-white/80">Ventaja</span>
              <span className="font-bold text-accent-amber">+{point.edge}%</span>
            </div>
          </div>
        </div>
      );
    }
    return null;
  };

  if (data.length === 0) {
    return (
      <div className={`panel-analytic flex h-[320px] flex-col items-center justify-center rounded-[24px] p-6 ${className}`}>
        <div className="mb-4 flex h-16 w-16 items-center justify-center rounded-full bg-white/5">
          <span className="material-symbols-outlined text-white/30 text-2xl">radar</span>
        </div>
        <p className="text-sm font-medium text-white/56">Radar de valor</p>
        <p className="mt-1 max-w-[250px] text-center text-xs text-white/32">
          No hay divergencias significativas entre el precio del mercado y la probabilidad del modelo.
        </p>
      </div>
    );
  }

  return (
    <div className={`panel-analytic rounded-[24px] p-6 ${className}`}>
      <div className="mb-6 flex items-center justify-between gap-4">
        <div>
          <div className="eyebrow">Radar de valor</div>
          <h3 className="mt-2 flex items-center gap-2 text-lg font-semibold text-white/90">
            <span className="material-symbols-outlined text-primary text-xl">radar</span>
            Radar de Valor
          </h3>
          <p className="mt-2 text-xs leading-6 text-white/44">
            Cruce entre la probabilidad implícita del mercado y la probabilidad estimada por Avenor.
          </p>
        </div>
        <div className="flex items-center gap-2 rounded-full border border-white/10 bg-white/5 px-3 py-1">
          <span className="h-2 w-2 rounded-full bg-accent-amber" />
          <span className="text-[10px] font-medium uppercase tracking-wider text-white/70">{data.length} señales activas</span>
        </div>
      </div>

      <div className="h-[280px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 10, right: 20, bottom: 20, left: -20 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border) / 0.15)" vertical={false} />
            <XAxis 
              type="number" 
              dataKey="impliedProb" 
              name="Implícita" 
              unit="%"
              domain={['auto', 'auto']}
              tick={{ fill: 'hsl(var(--muted-foreground))', fontSize: 11 }}
              tickLine={{ stroke: 'hsl(var(--border) / 0.3)' }}
              axisLine={{ stroke: 'hsl(var(--border) / 0.3)' }}
              label={{ value: 'Probabilidad implícita', position: 'insideBottom', offset: -15, fill: 'hsl(var(--muted-foreground))', fontSize: 11 }}
            />
            <YAxis 
              type="number" 
              dataKey="modelProb" 
              name="Modelo Avenor" 
              unit="%"
              domain={['auto', 'auto']}
              tick={{ fill: 'hsl(var(--muted-foreground))', fontSize: 11 }}
              tickLine={{ stroke: 'hsl(var(--border) / 0.3)' }}
              axisLine={{ stroke: 'hsl(var(--border) / 0.3)' }}
              label={{ value: 'Probabilidad estimada', angle: -90, position: 'insideLeft', offset: 0, fill: 'hsl(var(--muted-foreground))', fontSize: 11 }}
            />
            <ZAxis type="number" dataKey="size" range={[70, 360]} name="Stake" />
            <Tooltip 
              content={<CustomTooltip />} 
              cursor={{ strokeDasharray: '3 3', stroke: 'hsl(var(--primary) / 0.4)' }}
            />
            <Scatter name="Señales" data={data} animationDuration={600} animationEasing="ease-out">
              {data.map((entry, index) => {
                let color = "hsl(var(--primary))";
                if (entry.edge > 10) color = "hsl(var(--accent-magenta))";
                else if (entry.edge > 5) color = "hsl(var(--accent-amber))";
                return (
                  <Cell 
                    key={`cell-${index}`} 
                    fill={color} 
                    fillOpacity={0.68}
                    stroke={color}
                    strokeWidth={1.25}
                    className="cursor-crosshair transition-all duration-300 hover:fill-opacity-100"
                  />
                );
              })}
            </Scatter>
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
};
