import React from "react";
import { AreaChart, Area, ResponsiveContainer, XAxis, Tooltip } from "recharts";

type ChartPoint = { day: string; value: number };

const DEFAULT_DATA: ChartPoint[] = [
  { day: "Día 1", value: 120 },
  { day: "Día 5", value: 240 },
  { day: "Día 10", value: 180 },
  { day: "Día 15", value: 420 },
  { day: "Día 20", value: 560 },
  { day: "Día 25", value: 610 },
  { day: "Día 30", value: 740 },
];

const CustomTooltip = ({ active, payload, label }: any) => {
  if (active && payload && payload.length) {
    return (
      <div className="bg-popover border border-border p-2 rounded-lg shadow-xl">
        <p className="text-xs text-muted-foreground">{label}</p>
        <p className="text-sm font-bold text-primary">${payload[0].value}</p>
      </div>
    );
  }
  return null;
};

interface Props {
  data?: ChartPoint[];
  title?: string;
  subtitle?: string;
}

export const DashboardPerformanceChart: React.FC<Props> = ({
  data = DEFAULT_DATA,
  title = "Tendencia de performance",
  subtitle = "Últimos 30 días (demo)",
}) => {
  return (
    <div className="rounded-2xl bg-card border border-border p-6 flex flex-col h-auto">
      <h3 className="text-lg font-bold text-foreground mb-1">{title}</h3>
      <p className="text-xs text-muted-foreground mb-6">{subtitle}</p>

      <div className="w-full h-[180px] bg-muted/50 rounded-xl overflow-hidden mb-2 relative">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="gradientAreaPrimary" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="hsl(var(--primary))" stopOpacity={0.30} />
                <stop offset="95%" stopColor="hsl(var(--primary))" stopOpacity={0} />
              </linearGradient>
            </defs>

            <Tooltip content={<CustomTooltip />} cursor={{ stroke: "rgba(255,255,255,0.10)", strokeWidth: 1 }} />
            <XAxis dataKey="day" hide />

            <Area
              type="monotone"
              dataKey="value"
              stroke="hsl(var(--primary))"
              strokeWidth={3}
              fill="url(#gradientAreaPrimary)"
              dot={{ r: 4, fill: "hsl(var(--primary))", strokeWidth: 0, fillOpacity: 0.8 }}
              activeDot={{ r: 6, fill: "hsl(var(--primary))", stroke: "#fff", strokeWidth: 2 }}
            />
          </AreaChart>
        </ResponsiveContainer>

        <div className="absolute bottom-4 left-0 right-0 flex justify-between px-6 text-[10px] text-muted-foreground pointer-events-none">
          <span>{data?.[0]?.day ?? ""}</span>
          <span>{data?.[Math.floor(data.length / 2)]?.day ?? ""}</span>
          <span>{data?.[data.length - 1]?.day ?? ""}</span>
        </div>
      </div>
    </div>
  );
};
