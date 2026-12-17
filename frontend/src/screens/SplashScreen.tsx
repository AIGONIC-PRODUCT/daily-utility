import { useNavigate } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { Button } from '../components/ui/primitives';

/** First-launch brand frame; artwork and spacing follow the supplied splash reference. */
export function SplashScreen({ logo }: { logo: string }) {
  const navigate = useNavigate();
  return <div className="splash-screen"><div className="splash-glow"/><img src={logo} alt=""/><span>Daily Utility</span><p>Care, connected.</p><Button onClick={()=>navigate('/onboarding')}>Get started <ArrowRight/></Button><button onClick={()=>navigate('/login')}>I already have an account</button></div>;
}
