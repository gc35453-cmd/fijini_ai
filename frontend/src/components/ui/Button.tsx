import React from "react";

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "danger" | "outline";
  isLoading?: boolean;
}

export const Button = ({ children, variant = "primary", isLoading, className = "", ...props }: ButtonProps) => {
  const base =
  "inline-flex items-center justify-center px-4 py-2 rounded-lg font-medium text-sm transition-all gap-2 disabled:opacity-50 disabled:cursor-not-allowed";
  
  const variants = {
    primary: "bg-blue-600 text-white hover:bg-blue-700 shadow-sm",
    secondary: "bg-gray-100 text-gray-700 hover:bg-gray-200",
    danger: "bg-red-500 text-white hover:bg-red-600 shadow-sm",
    outline: "border border-gray-300 text-gray-700 hover:bg-gray-50",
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