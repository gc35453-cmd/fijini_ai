import React from "react";

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "danger" | "outline";
  isLoading?: boolean;
}

export const Button = ({ children, variant = "primary", isLoading, className = "", ...props }: ButtonProps) => {
  const base =
  "inline-flex items-center justify-center px-4 py-2 rounded-lg font-medium text-sm transition-all duration-150 gap-2 disabled:opacity-50 disabled:cursor-not-allowed active:scale-[0.97]";
  
  const variants = {
    primary: "bg-primary text-primary-foreground hover:bg-primary/90 shadow-sm",
    secondary: "bg-secondary text-secondary-foreground hover:bg-secondary/80",
    danger: "bg-destructive text-destructive-foreground hover:bg-destructive/90 shadow-sm",
    outline: "border border-input bg-background text-foreground hover:bg-accent hover:text-accent-foreground",
  };

  return (
  <button
    className={`${base} ${variants[variant]} ${className}`}
    {...props}
    disabled={isLoading || props.disabled}
  >
    {isLoading && (
      <span className="animate-spin h-4 w-4 border-2 border-current border-t-transparent rounded-full" />
    )}
    {children}
  </button>
);
};