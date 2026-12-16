import { Fragment } from 'react';
import type { ReactNode } from 'react';
import { ArrowLeftOutlined } from '@ant-design/icons';
import { Link } from 'react-router-dom';

export function PageHeader({
  eyebrow,
  title,
  sub,
  actions,
  back,
  breadcrumb,
}: {
  eyebrow?: ReactNode;
  title: ReactNode;
  sub?: ReactNode;
  actions?: ReactNode;
  back?: { to: string; label: string };
  breadcrumb?: { label: ReactNode; to?: string }[];
}) {
  return (
    <div>
      {breadcrumb ? (
        <div className="breadcrumb">
          {breadcrumb.map((item, index) => (
            <Fragment key={index}>
              {index > 0 && <span className="sep">/</span>}
              {item.to ? (
                <Link to={item.to}>{item.label}</Link>
              ) : (
                <span className="curr">{item.label}</span>
              )}
            </Fragment>
          ))}
        </div>
      ) : (
        back && (
          <Link to={back.to} className="crumb">
            <ArrowLeftOutlined style={{ fontSize: 11 }} />
            {back.label}
          </Link>
        )
      )}
      <div className="page-head">
        <div style={{ minWidth: 0 }}>
          {!breadcrumb && eyebrow && <div className="eyebrow">{eyebrow}</div>}
          <h1 className="page-title">{title}</h1>
          {sub && <div className="page-sub">{sub}</div>}
        </div>
        {actions && <div className="head-actions">{actions}</div>}
      </div>
    </div>
  );
}
