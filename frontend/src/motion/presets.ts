import type { Transition, Variants } from 'framer-motion';

export const motionDurations = { micro: 0.12, ui: 0.24, section: 0.4 } as const;
export const enterEase = [0.22, 1, 0.36, 1] as const;
export const exitEase = [0.4, 0, 1, 1] as const;
export const pageTransition: Transition = { duration: motionDurations.section, ease: enterEase };
export const pageVariants: Variants = {
  initial: { opacity: 0, y: 14, scale: 0.992 },
  animate: { opacity: 1, y: 0, scale: 1, transition: pageTransition },
  exit: { opacity: 0, y: -6, scale: 0.996, transition: { duration: motionDurations.ui, ease: exitEase } },
  reducedInitial: { opacity: 0 },
  reducedAnimate: { opacity: 1, transition: { duration: motionDurations.micro } },
  reducedExit: { opacity: 0, transition: { duration: motionDurations.micro } },
};
export const listVariants: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.04, delayChildren: 0.02 } },
};
export const itemVariants: Variants = {
  hidden: { opacity: 0, y: 8 },
  visible: { opacity: 1, y: 0, transition: { duration: motionDurations.ui, ease: enterEase } },
};
