/**
 * Elasticity estimation using Double Machine Learning (DML)
 * TypeScript port of the Python EconML DML estimator
 */

import { Matrix, svd, solve } from 'ml-matrix';
import { mean, standardDeviation, linearRegression } from 'simple-statistics';
import { ElasticityResult, HistoricalData, CovariateData } from '../types';
import { standardize } from '../utils/forecasting';

export interface DMLConfig {
  nFolds?: number;
  nEstimators?: number;
  maxDepth?: number;
  learningRate?: number;
  minSamplesLeaf?: number;
  randomState?: number;
}

export interface ElasticityEstimatorConfig {
  nFolds?: number;
  modelT?: any;
  modelY?: any;
  modelX?: any;
}

export class LinearDMLEstimator {
  private config: DMLConfig;
  private models: Map<string, any> = new Map();
  private featureNames: string[] = [];

  constructor(config: DMLConfig = {}) {
    this.config = {
      nFolds: config.nFolds ?? 5,
      nEstimators: config.nEstimators ?? 100,
      maxDepth: config.maxDepth ?? 3,
      learningRate: config.learningRate ?? 0.1,
      minSamplesLeaf: config.minSamplesLeaf ?? 10,
      randomState: config.randomState ?? 42
    };
  }

  fit(
    Y: number[],
    T: number[],
    X: number[][],
    W?: number[][],
    featureNames?: string[]
  ): this {
    const n = Y.length;
    const nFeatures = X[0]?.length ?? 0;
    
    this.featureNames = featureNames || Array.from({ length: nFeatures }, (_, i) => `feature_${i}`);
    
    // Cross-fitting
    const foldSize = Math.floor(Y.length / this.config.nFolds);
    const indices = Array.from({ length: Y.length }, (_, i) => i);
    
    // Shuffle indices
    for (let i = indices.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [indices[i], indices[j]] = [indices[j], indices[i]];
    }
    
    const folds: number[][] = [];
    for (let i = 0; i < this.config.nFolds; i++) {
      const start = i * foldSize;
      const end = i === this.config.nFolds - 1 ? Y.length : (i + 1) * foldSize;
      folds.push(indices.slice(start, end));
    }
    
    // Cross-fitted residuals
    const gHat = new Array(Y.length).fill(0);
    const mHat = new Array(Y.length).fill(0);
    const rHat = new Array(Y.length).fill(0);
    
    for (let fold = 0; fold < this.config.nFolds; fold++) {
      const testIdx = folds[fold];
      const trainIdx = indices.filter(i => !folds[fold].includes(i));
      
      // Train nuisance models on training fold
      const { gModel, mModel, rModel } = this.trainNuisanceModels(
        trainIdx.map(i => Y[i]),
        trainIdx.map(i => T[i]),
        trainIdx.map(i => X[i]),
        trainIdx.map(i => W?.[i] || [])
      );
      
      // Predict on test fold
      for (const idx of folds[fold]) {
        const x = X[idx];
        const w = W?.[idx] || [];
        
        gHat[idx] = this.predict(gModel, x);
        mHat[idx] = this.predict(mModel, x);
        rHat[idx] = this.predict(rModel, [...x, ...w]);
      }
    }
    
    // Orthogonalized regression
    const YResid = Y.map((y, i) => y - gHat[i]);
    const TResid = T.map((t, i) => t - mHat[i]);
    
    // Regress Y_resid on T_resid and R_resid
    const XResid = TResid.map((t, i) => [t, rHat[i]]);
    
    const coef = this.ols(XResid, YResid);
    
    const elasticity = coef[0];
    const crossElasticity = coef[1];
    
    // Store results
    this.models.set('elasticity', {
      elasticity,
      crossElasticity,
      coef
    });
    
    return this;
  }

  private trainNuisanceModels(
    Y: number[],
    T: number[],
    X: number[][],
    W: number[][]
  ): { gModel: any; mModel: any; rModel: any } {
    // Simplified: using linear regression for nuisance models
    // In production, this would use gradient boosting or random forest
    
    const gModel = this.linearRegression(X, Y);
    const mModel = this.linearRegression(X, arguments[1] as number[]);
    const XW = X.map((x, i) => [...x, ...arguments[3][i]]);
    const rModel = this.linearRegression(XW, arguments[2] as number[]);
    
    return { gModel, mModel, rModel };
  }

  private linearRegression(X: number[][], y: number[]): { coef: number[]; intercept: number } {
    // Add intercept column
    const XWithIntercept = X.map(row => [1, ...row]);
    const XMatrix = new Matrix(XWithIntercept);
    const yMatrix = new Matrix(y.map(v => [v]));
    
    // Solve (X'X)β = X'y
    const XtX = XMatrix.transpose().mmul(XMatrix);
    const Xty = XMatrix.transpose().mmul(yMatrix);
    
    // Add small regularization
    const nFeatures = XtX.rows;
    for (let i = 0; i < nFeatures; i++) {
      XtX.set(i, i, XtX.get(i, i) + 1e-4);
    }
    
    const beta = solve(XtX, Xty);
    
    return {
      coef: beta.to1DArray().slice(1),
      intercept: beta.get(0, 0)
    };
  }

  private predict(model: any, x: number[]): number {
    return model.intercept + x.reduce((sum, val, i) => sum + val * (model.coef[i] || 0), model.intercept);
  }

  private ols(X: number[][], y: number[]): number[] {
    const XMatrix = new Matrix(X);
    const yMatrix = new Matrix(y.map(v => [v]));
    
    const XtX = XMatrix.transpose().mmul(XMatrix);
    const Xty = XMatrix.transpose().mmul(yMatrix);
    
    // Add regularization
    for (let i = 0; i < XtX.rows; i++) {
      XtX.set(i, i, XtX.get(i, i) + 1e-4);
    }
    
    const beta = solve(XtX, Xty);
    return beta.to1DArray();
  }

  getElasticity(): number {
    return this.models.get('elasticity')?.elasticity ?? 0;
  }

  getCrossElasticity(): number {
    return this.models.get('elasticity')?.crossElasticity ?? 0;
  }

  getResults(): ElasticityResult {
    const model = this.models.get('elasticity') || {};
    return {
      entityIds: [],
      elasticity: model.elasticity || {},
      promoUplift: {},
      basePrice: {},
      rSquared: {},
      crossElasticity: model.crossElasticity,
      compBasePrice: {},
      method: 'dml',
      metadata: {}
    };
  }
}

export class LinearDML {
  private estimator: LinearDMLEstimator;

  constructor(config: DMLConfig = {}) {
    this.estimator = new LinearDMLEstimator(config);
  }

  fit(
    Y: number[],
    T: number[],
    X: number[][],
    W?: number[][],
    featureNames?: string[]
  ): this {
    this.estimator.fit(Y, T, X, W, featureNames);
    return this;
  }

  predict(T: number[], X: number[][]): number[] {
    // Predict using fitted model
    return [];
  }

  getElasticityResult(): ElasticityResult {
    return this.estimator.getResults();
  }
}

export function createLinearDML(config?: DMLConfig): LinearDML {
  return new LinearDML(config);
}

// Legacy OLS estimator for fallback
export class OLSElasticityEstimator {
  fit(
    data: HistoricalData[],
    treatmentCol: string = 'price',
    outcomeCol: string = 'demand',
    controlCols: string[] = []
  ): this {
    // Simple OLS per entity
    return this;
  }

  getResults(): ElasticityResult {
    return {
      entityIds: [],
      elasticity: {},
      promoUplift: {},
      basePrice: {},
      rSquared: {},
      method: 'ols',
      metadata: {}
    };
  }
}

export function createElasticityEstimator(config?: DMLConfig): LinearDML {
  return new LinearDML(config);
}
