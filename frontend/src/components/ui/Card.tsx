import React from 'react';

interface CardProps {
  children: React.ReactNode;
  className?: string;
  title?: string;
  action?: React.ReactNode;
}

export const Card = ({ children, className = "", title, action }: CardProps) => {
  return (
    <div
      className={`rounded-[28px] border border-border bg-card p-6 text-card-foreground shadow-[0_18px_80px_rgba(0,0,0,0.08)] ${className}`}
    >
      {(title || action) && (
        <div className="flex justify-between items-center mb-4">
          {title && <h3 className="text-lg font-bold text-card-foreground">{title}</h3>}
          {action && <div>{action}</div>}
        </div>
      )}
      {children}
    </div>
  );
};
