import React from "react";
import { Card } from "./Card";

interface StatCardProps {
  title: string;
  value: string | number;
  icon?: string;
  trend?: string;
  color?: string;
}

export const StatCard = ({ title, value, icon, color = "text-blue-600" }: StatCardProps) => {
  return (
    <Card>
      <div className="flex items-center justify-between">
        <div>
          <p className="text-sm font-medium text-gray-500">{title}</p>
          <p className={`text-3xl font-bold mt-1 ${color}`}>{value}</p>
        </div>
        {icon && <div className="text-2xl opacity-80">{icon}</div>}
      </div>
    </Card>
  );
};