import { Component, type ErrorInfo, type ReactNode } from "react";

/** Garde-fou d'affichage (tâche 156) : une carte dont le rendu lève une exception montre un
 * message à sa place au lieu de faire blanchir toute la page. */
export class ErrorBoundary extends Component<
  { children: ReactNode; message?: string },
  { erreur: Error | null }
> {
  state: { erreur: Error | null } = { erreur: null };

  static getDerivedStateFromError(erreur: Error) {
    return { erreur };
  }

  componentDidCatch(erreur: Error, info: ErrorInfo) {
    console.error("Carte en erreur :", erreur, info.componentStack);
  }

  render() {
    if (this.state.erreur) {
      return (
        <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
          {this.props.message ?? "Cette carte n'a pas pu s'afficher."}
        </p>
      );
    }
    return this.props.children;
  }
}
